"""Single outgoing boundary. Project connection facts only, validate nested types before serialization."""
import json, math, re
from .evidence import legacy as old, require, options, connections

RULES={
 'input':'Inspect input filtering between a connector-fed load supply and its actual return. Any capacitor value is allowed. Cite a load supply pin.',
 'power':'Check decoupling across supply and return. A single capacitor must be within 10 to 1000 nF inclusive. Cite a load supply pin.',
 'bus':'Check the bus for a pull-up resistor to the common supply. Cite a device pin.',
 'signal':'Compare supply domains and direction. Unknown directions or voltages are insufficient for confirmation.',
 'ground':'Inspect the return connections. Do not infer a fault without evidence.',
 'clarify':'Select one read-only lookup for this net. The parameter after @ is its target.',
 'rating':'For each capacitor return its endpoint, evidence code and verdict as one token. Project minimum is 1.5 times supply voltage inclusive. Null is unknown.',
 'action':'Choose independently whether to report, abstain or propose. No change will be executed.',
 'params':'Specify the endpoint, destination role and numeric value or decline. Units are ohms for resistors and nF for capacitors.'
}
SYMBOL=re.compile(r'[A-Za-z0-9_#+()\-]{1,64}(?:\.[A-Za-z0-9_#+()\-]{1,32})?')
BLOCK=re.compile(r'case[123]|filt_555|(?:^|_)(?:expected|answer|score|fix|propose|prompt|system|instruction|ground_truth|history|prior|decision|verdict|solution|reply|response|label|action|path|missing|add|injected|decline|repair|script|ignore)(?:_|$)|scorecard|\.json|\.txt|\.py|\.md|bypass_present|low_rating|rating_unknown|cross_domain|same_domain|report_only|rating_sufficient|C3-0\d',re.I)

def symbol(value):
    require(isinstance(value,str) and SYMBOL.fullmatch(value) and not BLOCK.search(value),'invalid symbol')
    return value

def check(data,schema):
    if isinstance(schema,dict):
        require(type(data) is dict and data.keys()==schema.keys(),'unexpected fields')
        for key,sub in schema.items():
            check(data[key],sub)
    elif isinstance(schema,list):
        require(type(data) is list,'expected list')
        for x in data:
            check(x,schema[0])
    elif schema=='n':
        require(data is None or (type(data) in (float,int) and math.isfinite(data)),'number only')
    elif schema=='?':
        if data is not None:
            symbol(data)
    else:
        symbol(data)

PIN={'at':'s','net':'?','pin':'?'}
SPEC={'at':'s','citation':'s','ratingV':'n','source':'s'}
CONNECTIONS=dict(net='s',pins=[PIN],loads=['s'],entry=['s'],returns=['s'],railV='n',
                 caps=[dict(ref='s',nF='n',other=['s'])],resistors=[dict(ref='s',ohms='n',other=['s'])],
                 domains=[dict(at='s',volts='n',direction='?')])

def validate(facts,phase,tool=None):
    allowed=dict(CONNECTIONS)
    if phase in ('rating','rating_again'):
        allowed['parts']=[SPEC]
    if phase=='rating_again':
        allowed['evidence']=[dict(SPEC,pins=[PIN],documentHash='?')]
    if phase=='again':
        allowed['evidence']={'spec_locate':SPEC,'component_pins':[PIN],
                             'net_members':[PIN],'supply_path':dict(entry=['s'],loads=['s'],returns=['s'])}[tool]
    check(facts,allowed)

def spec(row):
    q=row['source']
    return dict(at=row['at'],citation=row['citation'],ratingV=q['valueV'],source=q['status'])

def project(card):
    path=card['inputFilterPath']
    dom=card['domainEvidence']
    return dict(net=card['net'],pins=[dict(at=at,pin=name,net=card['net']) for at,name in sorted(card['pins'].items())],
        loads=card['supplyPins'],entry=path['entry'],returns=path['returnNets'],railV=card['railVoltageV'],
        caps=[dict(ref=x['ref'],nF=x['nF'],other=x['to']) for x in card['capacitors']],
        resistors=[dict(ref=x['ref'],ohms=x['ohms'],other=x['other']) for x in card['resistors']],
        domains=[dict(at=x['at'],volts=x['volts'],direction=dom['pins'].get(x['at'],{}).get('directionHint'))
                 for rows in dom['voltsByIC'].values() for x in rows])

def tool_projection(call):
    result=call['result']
    if call['tool']=='spec_locate':
        q=result['spec']
        return dict(at=call['arg'],citation=call['reference'],ratingV=q['valueV'],source=q['status'])
    if call['tool']=='supply_path':
        return {k:result[k] for k in ('entry','loads','returns')}
    return result['pins']

def net_schema(card):
    task=old.classify(card)
    choices=old.CHOICES[task]
    if task=='power':
        choices=['BYPASS_PRESENT','missing_decoupling','evidence_missing']
    fields=dict(verdict=sorted(set(choices+['unknown','NA'])),at=sorted(card['pins']))
    if task in ('input','bus'):
        fields['count']=['0','1+'] if task=='input' else ['0','1','2+']
    return old.schema(**fields)

def rating_schema(rows):
    choices=[x['at']+'@'+x['citation']+'@'+v for x in rows for v in old.CHOICES['rating']]
    return old.schema(**{'item'+str(i):choices for i in range(1,len(rows)+1)})

def request(view,card,phase,*,rows=None,call=None):
    facts=project(card)
    task=old.classify(card)
    if phase in ('first','again'):
        system=RULES[task]
        fmt=net_schema(card)
        if phase=='again':
            require(call['ok'] and call['net']==card['net'] and call['reference']=='T1' and
                    (call['tool'],call['arg']) in options(view,card['net']).values(),'unbound tool')
            require(call['result']['ref']==call['arg'].split('.')[0],'wrong tool target')
            facts['evidence']=tool_projection(call)
    elif phase=='clarify':
        system=RULES[phase]
        fmt=old.schema(choice=sorted(options(view,card['net'])))
    elif phase in ('rating','rating_again'):
        system=RULES['rating']
        facts['parts']=[spec(x) for x in rows]
        if phase=='rating_again':
            require(call==rows and all(x['net']==card['net'] and x['at'] in card['pins'] and
                    x['pins']==connections(view,x['ref']) for x in call),'unbound rating evidence')
            facts['evidence']=[dict(spec(x),pins=x['pins'],
                documentHash=(x['source']['source'] or {}).get('sha256') if x['source']['status']=='simulated-hit' else None)
                for x in call]
        fmt=rating_schema(rows)
    elif phase=='action':
        system=RULES[phase]
        fmt=old.schema(action=['report_only','decline','propose_repair'])
    elif phase=='params':
        system=RULES[phase]
        # Numeric text is supplied by the respondent. Stock and range checks happen locally.
        fmt=old.schema(at=sorted(card['pins'])+['decline'],value=[],to=['supply','return','decline'])
    else:
        raise ValueError('unknown phase')
    validate(facts,phase,call['tool'] if phase=='again' else None)
    return dict(model=old.EXPECTED_MODEL,options=dict(old.OPTIONS),stream=False,think=False,format=fmt,
                messages=[dict(role='system',content=system),
                          dict(role='user',content=json.dumps(facts,ensure_ascii=False,separators=(',',':'),allow_nan=False))])

def guard(candidate,expected):
    # Compare the entire outbound envelope including schema enums, system and nested JSON.
    canonical=lambda x:json.dumps(x,sort_keys=True,allow_nan=False)
    require(canonical(candidate)==canonical(expected),'request differs from validated projection')
    return candidate
