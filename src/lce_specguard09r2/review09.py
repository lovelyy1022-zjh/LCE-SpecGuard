"""Offline R2. Check the respondent's claim and cited endpoint together on both turns."""
from math import isfinite
from lce_specguard09r1.review09 import Review as ParentReview, eligible
from lce_specguard09r1.evidence import legacy as old, EvidenceTools, require
from . import VERSION

PENDING={'NA','unknown','INSUFFICIENT_EVIDENCE','evidence_missing'}

def domain_errors(card,at,same):
    dom=card['domainEvidence']
    # A repeated pin or two pins on one IC cannot supply a second independent domain.
    pins=dom['pins']
    volts={}
    for group in dom['voltsByIC'].values():
        for item in group:
            p,v=item['at'],item['volts']
            if (p not in pins or p not in card['icPins'] or p not in card['pins']
                    or type(v) not in (int,float) or not isfinite(v) or v<=0
                    or p in volts and volts[p]!=v):
                return ['domain-data-invalid']
            volts[p]=v
    refs={p.split('.')[0] for p in volts}
    if (not dom['applicable'] or dom['icsWithoutDomain'] or set(volts)!=set(pins)
            or not refs==set(dom['byIC']) or len(refs)<2 or at not in volts
            or any(not rails for rails in dom['byIC'].values())):
        return ['domain-sides-incomplete']
    if same:
        return [] if len(set(volts.values()))==1 else ['domain-disagreement']
    # Require a directed high-to-low pair involving this endpoint.
    for a,va in volts.items():
        for b,vb in volts.items():
            if (at in (a,b) and va>vb and a.split('.')[0]!=b.split('.')[0]
                    and pins[a]['directionHint']=='driver-hint' and pins[b]['directionHint']=='receiver-hint'):
                return []
    return ['no-directed-pair-at-anchor']

def bus_errors(card,obj):
    parts=card['resistors']
    v,at=obj['verdict'],obj['at']
    count=str(len(parts)) if len(parts)<2 else '2+'
    errors=[]
    if obj.get('count')!=count or str(card['resistorCount'])!=str(len(parts)):
        errors.append('resistor-count-mismatch')
    if at not in card['icPins'] or at not in card['domainEvidence']['pins']:
        errors.append('not-bus-device-pin')
    try:
        rail=old.resolve_role(card,'supply')
    except ValueError:
        return errors+['unresolved-bus-supply']
    refs={x['ref'] for x in parts}
    if len(refs)!=len(parts) or any(sum(p.split('.')[0]==r for p in card['pins'])!=1 for r in refs):
        errors.append('resistor-identity-mismatch')
    low,high=card['thresholds']['pullupRangeOhms']
    states=[]
    for part in parts:
        value=part['ohms']
        if len(part['other'])!=1 or not part['other'][0]:
            states.append('unknown')
        elif part['other']!=[rail]:
            states.append('wrong-rail')
        elif type(value) not in (float,int) or not isfinite(value):
            states.append('unknown')
        else:
            states.append('good' if low<=value<=high else 'out-of-range')
    if v=='bad_resistor' and not any(s in ('wrong-rail','out-of-range') for s in states):
        errors.append('no-demonstrated-resistor-fault')
    if v=='compliant:pullup_present' and (not states or set(states)!={'good'}):
        errors.append('pullup-not-supported')
    return errors

def conflicts(card,obj):
    v,at=obj['verdict'],obj['at']
    issues=[x['kind'] for x in old.conflict_details(card,v,at)]
    if v in ('SAME_DOMAIN','CROSS_DOMAIN'):
        issues+=domain_errors(card,at,v=='SAME_DOMAIN')
    if v in ('bad_resistor','missing_pullup','compliant:pullup_present'):
        issues+=bus_errors(card,obj)
    if v in ('missing_decoupling','missing_input_capacitor','BYPASS_PRESENT'):
        path=card['inputFilterPath']
        screen=card['capacitorScreening']
        loads=path['loads'] if path['applies'] else screen['supplyLoads']
        if at not in card['supplyPins'] or at not in {x['at'] for x in loads}:
            issues.append('not-load-supply-pin')
        if path['applies']:
            if not path['returnNets'] or not path['entry']:
                issues.append('incomplete-input-path')
            if obj.get('count')!=('1+' if path['trueInputCapacitors'] else '0'):
                issues.append('input-count-mismatch')
        elif not screen['referenceNets'] or (v=='missing_decoupling' and any(
                c['nF'] is None and c['crossesReturnNet'] for c in screen['perCapacitor'])):
            issues.append('decoupling-evidence-incomplete')
    return issues

class Review(ParentReview):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.run.update(version=VERSION)

    def fail(self,t,stage,exc):
        super().fail(t,stage,exc)
        if stage=='net' and 'final' not in t:
            self.run['pending'].append(dict(parent=t['id'],net=t['net'],at=t.get('first',{}).get('at'),
                reason='incomplete-response',nextStep='检查回答、引用和工具失败记录，人工复核。'))

    def diagnose(self,t):
        net,card=t['net'],t['facts']
        first=t['first']=self.ask(t,'first')
        self.run['reviews'][net]=first
        final=first
        issues=conflicts(card,first)
        if issues:
            rc=t['recheck']=dict(conflicts=issues,second=None,state='incomplete')
            tool=EvidenceTools(self.view,net,self.lib)
            pick=self.ask(t,'clarify')['choice']
            call=rc['call']=tool.dispatch(*tool.choices[pick])
            require(call['ok'],'invalid evidence argument')
            final=rc['second']=self.ask(t,'again',call=call)
            issues=rc['remaining']=conflicts(card,final)
            if issues or final['verdict'] in PENDING:
                rc['state']='unresolved'
                self.run['unresolved'].append(t['id'])
            else:
                rc['state']='consistent'
        t['final']=final
        v,at=final['verdict'],final['at']
        if v in PENDING or issues:
            self.run['pending'].append(dict(parent=t['id'],net=net,at=at,reason=','.join(issues) or v,
                nextStep='核对元件身份、引脚、数量、回流端及两侧供电和方向。'))
        if v not in old.CATEGORIES:
            return
        confirmed=not issues
        if v=='CROSS_DOMAIN':
            pairs=old.screening(self.view,net)['domain'].get('highToLowPairs',[])
            confirmed=confirmed and any(at in (p['driver'],p['receiver']) for p in pairs)
        category=old.CATEGORIES[v]
        if v=='CROSS_DOMAIN' and not confirmed:
            category='over_voltage_risk_unconfirmed'
        finding=dict(id=t['id'],net=net,category=category,evidence=at,confirmed=confirmed,
                     designator=at.split('.')[0],pin=at.split('.')[1],message=v)
        self.run['findings'].append(finding)
        if confirmed and category in old.REPAIR_OPS:
            self.action(t,old.REPAIR_OPS[category])


    def action(self,t,op):
        t['action']=self.ask(t,'action')['action']
        if t['action']!='propose_repair':
            return
        args=t['parameters']=self.ask(t,'params')
        if any(value.strip().casefold()=='decline' for value in args.values()):
            t['parameterDecision']='decline'
            return
        t['parameterDecision']='submitted'
        p=dict(net=t['net'],findingId=t['id'],op=op,at=args['at'],reason=t['final']['verdict'],
               evidence=t['final']['at'])
        self.run['proposals'].append(p)
        try:
            require(args['at']==p['evidence'],'different target')
            require(args['to']==('return' if op=='add_decoupling' else 'supply'),'invalid destination role')
            p.update(value=old.normalize(op,args['value']),to=old.resolve_role(t['facts'],args['to']))
            reason=old.extra_checks(self.view,t['facts'],p)
            require(not reason,reason)
            preview=old.gate_plan([p],self.view,allow_write=True,strict=True)
            self.run['validation'].append(preview)
            require(not preview['rejectedWholePlan'],'preflight rejected')
        except ValueError as exc:
            self.run['rejected'].append(dict(parent=t['id'],reason=str(exc)))
