"""09 R1 read-only engine. The legacy client supplies loopback transport only."""
import time
from .evidence import (legacy as old, require, make_card, ratings, EvidenceTools,
                       Library, save, connections)
from .protocol import request, guard
from . import VERSION

def eligible(run):
    plans=run['validation']
    if not (run['finalized'] and not run['failures'] and not run['rejected']
            and len(run['proposals'])==len(plans)==1):
        return False
    p=plans[0]
    return (p['rejectedWholePlan'] is False and p['acceptedCount']==1 and p['rejectedCount']==0
            and p['accepted'][0]['proposal']==run['proposals'][0])

def parse_rating(obj,rows):
    answers={}
    allowed={(x['at'],x['citation']) for x in rows}
    for token in obj.values():
        at,citation,v=token.split('@')
        require((at,citation) in allowed and at not in answers,'invalid or duplicate citation')
        answers[at]=dict(at=at,citation=citation,verdict=v)
    require(len(answers)==len(rows),'incomplete rating answer')
    return answers

def conflicts(card,obj):
    verdict=obj['verdict']
    kinds=[x['kind'] for x in old.conflict_details(card,verdict,obj['at'])]
    if card['inputFilterPath']['applies'] and verdict in ('BYPASS_PRESENT','missing_input_capacitor'):
        if obj['at'] not in card['supplyPins'] or obj.get('count')!=('0' if verdict=='missing_input_capacitor' else '1+'):
            kinds.append('input-object-mismatch')
    if verdict=='CROSS_DOMAIN':
        hints={x['directionHint'] for x in card['domainEvidence']['pins'].values()}
        if not {'driver-hint','receiver-hint'}<=hints:
            kinds.append('direction-incomplete')
    return kinds

class Review:
    def __init__(self,source,client,library):
        self.source=source
        self.view=source.view
        self.client=client
        self.lib=library
        self.start=time.monotonic()
        self.run=dict(version=VERSION,mode=client.mode,readOnly=True,executable=False,executed=False,
                      finalized=False,eligible=False,tools=[],requests=[],proposals=[],validation=[],
                      rejected=[],failures=[],findings=[],pending=[],unresolved=[],ratings={},reviews={})

    def ask(self,t,phase,**kwargs):
        suffix={'first':'','again':'_reanswer','rating_again':'_rating_reanswer'}.get(phase,'_'+phase)
        label=t['id']+suffix
        require(len(self.run['requests'])<old.LIMIT*4+1 and time.monotonic()-self.start<old.SECONDS,'budget exhausted')
        req=request(self.view,t['facts'],phase,**kwargs)
        row=dict(label=label,phase=phase,parent=t['id'],request=req)
        self.run['requests'].append(row)
        try:
            guard(req,request(self.view,t['facts'],phase,**kwargs))
            raw=self.client.respond(req,label)
            row['raw']=raw
            parsed=old.decode(raw,req['format'])
            row['parsed']=parsed
            return parsed
        except Exception as exc:
            row['error']=repr(exc)
            raise

    def fail(self,t,stage,exc):
        self.run['failures'].append(dict(parent=t['id'],net=t['net'],stage=stage,error=repr(exc)))
        self.run['unresolved'].append(t['id']+'_'+stage)

    def rate(self,t):
        parent=t['id']+'_rating'
        rows=ratings(self.view,t['facts'],self.lib,parent)
        if not rows:
            return
        rec=dict(parent=parent,net=t['net'],items=rows,triggered=False,lookup=None,second=None,
                 resolved=False,state='incomplete',final={})
        self.run['ratings'][t['net']]=rec
        for x in rows:
            rec['final'][x['at']]='pending'
        try:
            first=rec['first']=parse_rating(self.ask(t,'rating',rows=rows),rows)
            conflicts=[x['at'] for x in rows if first[x['at']]['verdict'] in ('RATING_SUFFICIENT','LOW_RATING')
                       and first[x['at']]['verdict']!=x['screen']]
            rec['conflicts']=conflicts
            final=first
            if conflicts:
                rec['triggered']=True
                # A single batched local lookup for this rating parent, separate from the net question.
                extra=ratings(self.view,t['facts'],self.lib,parent)
                rec['lookup']=dict(tool='spec_locate_many',parent=parent,items=extra)
                require(extra==rows,'source or object changed during recheck')
                final=rec['second']=parse_rating(self.ask(t,'rating_again',rows=rows,call=extra),rows)
            for x in rows:
                at=x['at']
                verdict=final[at]['verdict']
                if verdict==x['screen'] and verdict in ('LOW_RATING','RATING_SUFFICIENT'):
                    rec['final'][at]=verdict
                elif verdict in ('LOW_RATING','RATING_SUFFICIENT'):
                    rec['final'][at]='conflict'
            rec['resolved']=not any(v in ('pending','conflict') for v in rec['final'].values())
            rec['state']='supported' if rec['resolved'] else ('unresolved' if rec['triggered'] else 'pending')
            if rec['triggered'] and not rec['resolved']:
                self.run['unresolved'].append(parent)
        except Exception as exc:
            rec['error']=repr(exc)
            self.fail(t,'rating',exc)
        for x in rows:
            at=x['at']
            if rec['final'][at] in ('pending','conflict'):
                self.run['pending'].append(dict(parent=parent,at=at,net=t['net'],reason=rec['final'][at],
                    nextStep='核对该料号的厂家原件、工作电压和回流端，证据不足时不判耐压。'))

    def diagnose(self,t):
        card,net=t['facts'],t['net']
        first=t['first']=self.ask(t,'first')
        self.run['reviews'][net]=first
        final=first
        kinds=conflicts(card,first)
        if kinds:
            rc=t['recheck']=dict(conflicts=kinds,second=None,state='incomplete')
            tool=EvidenceTools(self.view,net,self.lib)
            pick=self.ask(t,'clarify')['choice']
            call=rc['call']=tool.dispatch(*tool.choices[pick])
            require(call['ok'],'invalid evidence argument')
            final=rc['second']=self.ask(t,'again',call=call)
            remaining=rc['remaining']=conflicts(card,final)
            if remaining or final['verdict'] in ('NA','unknown','INSUFFICIENT_EVIDENCE','evidence_missing'):
                rc['state']='unresolved'
                self.run['unresolved'].append(t['id'])
            else:
                rc['state']='consistent'
        t['final']=final
        v,at=final['verdict'],final['at']
        if v in ('NA','unknown','INSUFFICIENT_EVIDENCE','evidence_missing'):
            self.run['pending'].append(dict(parent=t['id'],net=net,at=at,reason=v,
                                           nextStep='补查连接、供电域、方向及手册。'))
        if v not in old.CATEGORIES:
            return
        confirmed=not conflicts(card,final)
        if v=='CROSS_DOMAIN':
            dom=old.screening(self.view,net)['domain']
            confirmed=confirmed and bool(dom.get('highToLowPairs'))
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

    def review(self):
        nets=sorted(self.source.read_context()['nets'])
        require(0<len(nets)<=old.LIMIT,'invalid net count')
        for i,net in enumerate(nets,1):
            t=dict(id=f'N{i}',net=net)
            self.run['tools'].append(t)
            try:
                t['facts']=make_card(self.view,net)
                self.diagnose(t)
            except Exception as exc:
                self.fail(t,'net',exc)
                if isinstance(exc,(OSError,TimeoutError)):
                    break
            if 'facts' in t:
                self.rate(t)
        self.run['finalized']=not self.run['failures'] and len(self.run['reviews'])==len(nets)
        self.run['eligible']=eligible(self.run)
        self.run['unresolvedCount']=len(self.run['unresolved'])
        self.run['ratingUnresolvedCount']=sum(not r['resolved'] for r in self.run['ratings'].values())
        self.run['completeReview']=bool(self.run['finalized'] and not self.run['unresolved'] and not self.run['pending'])
        return self.run
