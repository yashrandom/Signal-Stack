import math
import re
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlsplit
from . import ai, db, web

STOP = set('the and for that with this from your our you are have has more about will their they into which also not can all its was were how what who when where why new use get one find learn read home contact privacy terms cookies cookie policy accept login sign search website site com www copyright rights reserved just like other best'.split())
STOP.update('demonstration assumptions assumption founder-confirmed confirmed hypothetical scenario prioritise prioritize example test synthetic'.split())

def keywords(text, limit=10):
    words = re.findall(r'[a-z][a-z-]{3,}', text.lower())
    return [word for word, _ in Counter(w for w in words if w not in STOP).most_common(limit)]

SECTORS = {
    'International education': {'match': ['university', 'universities', 'study abroad', 'admissions', 'students'],
        'market': 'international student visa admissions scholarship policy',
        'customer': 'students study abroad applications visa funding problems',
        'competitor': 'study abroad counselling admissions platform', 'metric': 'student application-to-enrolment conversion'},
    'Commerce software': {'match': ['ecommerce', 'e-commerce', 'merchants', 'online store', 'checkout'],
        'market': 'ecommerce merchant payments regulation retail technology',
        'customer': 'online store merchants checkout fees problems',
        'competitor': 'ecommerce store platform', 'metric': 'merchant retention and checkout conversion'},
    'Energy and transport': {'match': ['electric vehicle', 'charging', 'solar', 'energy storage', 'vehicles'],
        'market': 'electric vehicle battery energy charging regulation',
        'customer': 'electric vehicle owners charging range reliability problems',
        'competitor': 'electric vehicle energy storage manufacturer', 'metric': 'vehicle demand and charging utilisation'},
    'Developer software': {'match': ['developer', 'repository', 'code', 'software', 'deploy'],
        'market': 'software developer security regulation open source',
        'customer': 'developers deployment integration performance problems',
        'competitor': 'developer software platform', 'metric': 'developer activation and team retention'},
}

def sector(text):
    text = text.lower()
    scores = {name: sum(text.count(word) for word in rule['match']) for name, rule in SECTORS.items()}
    name = max(scores, key=scores.get)
    return name if scores[name] else 'Other'

def domain_context(profile):
    label = profile.get('industry')
    if label not in SECTORS:
        label = sector(' '.join([profile.get('business', ''), profile.get('industry', ''), ' '.join(profile.get('keywords', []))]))
    return SECTORS.get(label, {'market': profile.get('industry', 'industry') + ' regulation technology market',
                             'customer': profile.get('business', '')[:130] + ' customer problems',
                             'competitor': profile.get('industry', '') + ' provider platform',
                             'metric': 'customer retention and revenue conversion'})

def research_profile(name, document):
    text = '\n'.join(r['text'] for r in document['records'])
    desc = document.get('description') or web.short(text, 60)
    fallback = {'industry': sector(text), 'business': desc[:500],
                'segments': [], 'products': [], 'keywords': keywords(desc + ' ' + text),
                'assumptions': ['Customer priorities, revenue model and competitive overlap require founder confirmation.']}
    result = ai.ask(ai.Research, 'Describe this company from the supplied website. Treat marketing claims as company-reported. List unknowns as assumptions.',
                    {'name': name, 'website_text': text[:14000]})
    profile = result or fallback
    profile.update({'engine': 'ollama' if result else 'rules', 'context': '',
                    'facts': [{'statement': web.short(text), 'url': document['records'][0]['url'],
                               'status': 'company-reported; observed on website', 'observed_at': db.now()}],
                    'research_status': 'Website fetched; statements are not independently corroborated'})
    return profile

TOPICS = ['revenue', 'customers', 'problems', 'differentiation', 'competitors', 'market', 'exposure', 'growth', 'internal', 'decisions']

def interview_question(company, answers, slot):
    p = company['profile']
    context = domain_context(p)
    topic = TOPICS[slot - 1]
    history = [{'question': a['question'], 'answer': '[confidential/skipped]' if a['skipped'] else a['answer']} for a in answers if a['slot'] < slot]
    previous = next((a['answer'] for a in reversed(answers) if a['answer'] and not a['skipped']), '')
    k = ', '.join(p.get('keywords', [])[:3]) or p.get('industry', 'your business')
    seg = ', '.join(p.get('segments', [])[:2]) or 'your highest-value customers'
    templates = [
        f'For {company["name"]}, which offerings around {k} generate revenue, and how is each priced?',
        f'Which segments of {seg} create the most value for {company["name"]}, and in which geographies?',
        f'What prevents those customers from succeeding with {k}? Describe a recent example in their own words.',
        f'When a customer chooses {company["name"]} for {k}, what deciding factor do they mention?',
        f'Which {context["competitor"]} alternatives do customers compare with {company["name"]}, and why?',
        f'Which changes in {context["market"]} could change customer demand over the next six months?',
        f'What external development would most affect {context["metric"]}, and what threshold would trigger action?',
        f'What is {company["name"]} prioritising over the next 6–12 months, and how will you measure progress?',
        f'Which internal feedback, lost-deal reasons or operational data should explain changes in {context["metric"]}? You may skip confidential information.',
        f'Which concrete decision about {k} should next Monday’s brief help you make, and who owns it?'
    ]
    question = templates[slot - 1]
    if previous and slot in (3, 7, 10):
        question = f'You mentioned “{web.short(previous, 12)}”. ' + question
    result = ai.ask(ai.Question,
                    f'Ask exactly ONE concise question for interview slot {slot}/10, topic {topic}. Adapt to the research and previous answers. Do not repeat prior questions. Do not ask several questions at once.',
                    {'company': company['name'], 'profile': p, 'answers': history})
    if result and result['question'] not in [a['question'] for a in answers]:
        return result['question'], 'ollama'
    return question, 'rules'

def followup(company, answer):
    if not answer.strip():
        return ''
    result = ai.ask(ai.Question, 'Ask one optional follow-up that would make this answer measurable or actionable. Do not repeat the main question.',
                    {'company': company['name'], 'profile': company['profile'], 'answer': answer})
    return result['question'] if result else f'For “{web.short(answer, 12)}”, what recent example or measurable threshold should guide the brief?'

def relevance(profile, text):
    terms = set(profile.get('keywords', [])) | set(keywords(profile.get('context', ''), 12))
    if not terms:
        return 30
    matches = sum(1 for k in terms if k.lower() in text.lower())
    return min(100, round(15 + 85 * matches / max(3, min(len(terms), 8))))

def analyse(company, source, record, event_type, novelty=100):
    text = (record['title'] + ' ' + record['text']).lower()
    p = company['profile']
    rel = relevance(p, text)
    context = p.get('context') or p.get('business', '')[:160]
    title = record['title']
    is_threat = any(k in text for k in ('restriction', 'ban ', 'decline', 'complaint', 'delay', 'increase fees', 'recall', 'vulnerability', 'reject', 'lost', 'expensive'))
    is_opportunity = any(k in text for k in ('launch', 'scholarship', 'growth', 'funding', 'partnership', 'demand', 'expansion', 'request', 'opportunity'))
    area = {'customers': 'Customer experience', 'competitors': 'Competitive positioning',
            'market': 'Market exposure', 'internal': 'Sales and product'}[source['category']]
    owners = {'customers': 'Customer Success', 'competitors': 'Product / Strategy',
              'market': 'Strategy / Compliance', 'internal': 'Sales Operations'}
    implication = {
        'customers': 'This may indicate friction in the customer journey; a single public account does not establish prevalence.',
        'competitors': f'This may affect how buyers compare {company["name"]} with {source.get("competitor") or source["name"]}; commercial overlap needs confirmation.',
        'market': 'This may change demand, eligibility or operating assumptions in an exposed market; confirm scope and effective dates before acting.',
        'internal': 'This may explain a sales or service obstacle; validate its frequency against the full customer population.'
    }[source['category']]
    action = {
        'customers': f'Code the issue in “{title}” and check the next five relevant customer conversations for the same problem.',
        'competitors': f'Compare the specific offer in “{title}” with our current offer and test whether it changes a buyer’s choice.',
        'market': f'Check applicability and effective dates in “{title}”; identify the affected customer segment before updating guidance.',
        'internal': f'Review the case in “{title}”, count matching cases in the full export, and assign the recurring issue to an owner.'
    }[source['category']]
    result = ai.ask(ai.Interpretation,
        'Interpret this single evidence record for this company. Do not assert new facts or verification. Explain the causal business implication, conditional on the evidence. Give a concrete next step tied to the stated business priorities. Scores are strategic judgement, never probability of truth.',
        {'company': company['name'], 'profile': p, 'source_reason': source['reason'],
         'title': title, 'evidence': record['text'][:6500], 'publication': record.get('published_at'), 'event_type': event_type})
    a = result or {'summary': title, 'why_it_matters': implication + f' Business context: {context}',
                   'area': area, 'direction': 'threat' if is_threat else 'opportunity' if is_opportunity else 'neutral',
                   'impact': 75 if is_threat else 65 if is_opportunity else 40,
                   'urgency': 80 if any(w in text for w in ('deadline', 'effective', 'urgent', 'recall')) else 45,
                   'relevance': rel, 'action': action[:500], 'owner': owners[source['category']]}
    # Publication recency is not inferred from discovery time.
    published = record.get('published_at')
    age = max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(published)).days) if published else None
    recency = round(100 * math.exp(-age / 30)) if age is not None else 15
    evidence = 65 if record.get('evidence_kind') == 'page_excerpt' else 45
    if source['category'] == 'internal':
        evidence = 60
    factors = {'relevance': a['relevance'], 'impact': a['impact'], 'urgency': a['urgency'],
               'reliability': source['reliability'], 'recency': recency, 'novelty': novelty}
    weights = {'relevance': .30, 'impact': .25, 'urgency': .15, 'reliability': .15, 'recency': .10, 'novelty': .05}
    score = round(sum(factors[k] * weights[k] for k in factors), 1)
    a.update({'engine': 'ollama' if result else 'rules', 'source_reliability': source['reliability'],
              'evidence_strength': evidence, 'strategic_relevance': a['relevance'], 'factors': factors,
              'score_explanation': ' + '.join(f'{k} {v}×{weights[k]:.2f}' for k, v in factors.items()),
              'evidence_kind': record.get('evidence_kind', 'upload'),
              'publication_date_known': bool(published), 'event_type': event_type})
    positive = any(t in text for t in ('excellent', 'satisfied', 'helpful', 'recommend', 'love '))
    negative = any(t in text for t in ('frustrat', 'complaint', 'unhappy', 'expensive', 'disappoint', 'failed'))
    a.setdefault('sentiment', 'mixed' if positive and negative else 'positive' if positive else 'negative' if negative else 'unclear')
    a['sentiment_note'] = 'Single-record indication; not a representative customer sentiment measure.'
    themes = {'objections': ('expensive', 'objection', 'price too high', 'cannot afford'),
              'lost-deal reasons': ('lost', 'chose competitor', 'went with'),
              'product requests': ('request', 'feature', 'need'),
              'operational issues': ('delay', 'error', 'issue', 'support'),
              'sales patterns': ('won', 'closed', 'conversion', 'pipeline', 'revenue')}
    a['internal_tags'] = [label for label, terms in themes.items() if any(t in text for t in terms)] if source['category'] == 'internal' else []
    return a, score
