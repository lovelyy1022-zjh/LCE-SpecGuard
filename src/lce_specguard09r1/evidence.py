"""Local, fail-closed material lookup. No original manufacturer documents admitted."""
from hashlib import sha256
import json, math
from pathlib import Path
from lce_specguard09 import review09 as legacy

PINS={'real':'29f07438df94a6cdcf0a44e1a962aabb8e4a8e49c2abd7857d5720a61b64be83',
      'simulated':'bf2b69054d443a737d2f04803005840a36668d28d246bdb2646dfa6deaf1751f'}

def require(test, message):
    if not test:
        raise ValueError(message)

def digest(data):
    return sha256(data).hexdigest()

def read(p):
    return json.loads(Path(p).read_bytes())

def save(p,data):
    with Path(p).open('x',encoding='utf8') as fp:
        json.dump(data,fp,ensure_ascii=False,indent=2,allow_nan=False)

class Library:
    def __init__(self,root,*,simulation=False):
        self.root=Path(root)
        self.kind='simulated' if simulation else 'real'

    def lookup(self,comp):
        ident=legacy.identity_of_component(comp)
        part=ident['manufacturerPart']
        result=dict(identity=ident,kind=self.kind,valueV=None,source=None,manufacturerVerified=False)
        def finish(status,**extra):
            return dict(result,status=status,**extra)
        if not part:
            return finish('identity-incomplete')
        try:
            data=(self.root/'entries.json').read_bytes()
            if digest(data)!=PINS[self.kind]:
                return finish('tampered')
            matches=[x for x in json.loads(data)['entries'] if x['manufacturerPart']==part]
            if not matches:
                return finish('miss')
            row,=matches
            src=row['source']
            result['source']=dict(entryId=row['entryId'],manufacturer=row['manufacturer'],
                                  **{k:src[k] for k in ('documentId','revision','page','table','sha256')})
            if any(ident.get(k) and row.get(k) and ident[k]!=row[k]
                   for k in ('manufacturer','supplierPart')):
                return finish('conflict')
            path=(self.root/src['path']).resolve()
            if not path.is_relative_to(self.root.resolve()) or digest(path.read_bytes())!=src['sha256']:
                return finish('tampered')
            if self.kind=='real':
                return finish('excerpt-only')
            par=row['parameters']['ratedVoltage']
            value=float(par['value'])*{'mV':.001,'V':1}[par['unit']]
            require(row['simulated'] and math.isfinite(value) and value>0,'fixture')
            return finish('simulated-hit',valueV=value)
        except OSError:
            return finish('unavailable')

def members(view,net):
    return sorted(view.net_members(net))

def options(view,net):
    pins=members(view,net)
    require(all(view.pin_net(*at.split('.',1))==net for at in pins),'endpoint not attached to net')
    objects=sorted(set(pins)|{at.split('.')[0] for at in pins})
    return {tool+'@'+arg:(tool,arg) for tool in ('net_members','component_pins','spec_locate','supply_path')
            for arg in (pins if tool=='supply_path' else objects)}

def connections(view,ref):
    return [dict(at=ref+'.'+str(p['pinNumber']),net=p.get('net'),pin=p.get('pinName'))
            for p in view.components[ref]['pins']]

class EvidenceTools:
    def __init__(self,view,net,library):
        self.view,self.net,self.library=view,net,library
        self.choices=options(view,net)
        self.calls=[]

    def dispatch(self,tool,arg):
        entry=dict(tool=tool,arg=arg,net=self.net,ok=False,status='invalid-argument')
        self.calls.append(entry)
        if not isinstance(arg,str) or (tool,arg) not in self.choices.values():
            return entry
        ref=arg.split('.')[0]
        # Only map endpoints after checking the complete endpoint on this net.
        result={'ref':ref}
        if tool=='spec_locate':
            result['spec']=self.library.lookup(self.view.components[ref])
            status=result['spec']['status']
        elif tool=='component_pins':
            status='pins'
            result['pins']=connections(self.view,ref)
        elif tool=='net_members':
            status='members'
            result['pins']=[p for r in sorted({x.split('.')[0] for x in members(self.view,self.net)})
                            for p in connections(self.view,r) if p['net']==self.net]
        else:
            status='supply'
            path=legacy.input_filter_path_facts(self.view,self.net)
            result.update(entry=path['entry'],loads=[x['at'] for x in path['loads']],returns=path['returnNets'])
        entry.update(ok=True,status=status,result=result,reference='T'+str(len(self.calls)))
        return entry

def make_card(view,net):
    card=legacy.build_card(view,net,None,with_spec=False)
    require(set(card['pins'])==set(members(view,net)), 'net/pin mismatch')
    return card

def ratings(view,card,lib,parent):
    rows=[]
    rail=card['railVoltageV']
    if rail is None or not card['supplyPins']:
        return rows
    require(math.isfinite(rail) and rail>0,'invalid supply')
    for cap in card['capacitors']:
        ref=cap['ref']
        pins=connections(view,ref)
        on=[p['at'] for p in pins if p['net']==card['net']]
        require(len(on)==1 and on[0] in card['pins'],'ambiguous capacitor endpoint')
        q=lib.lookup(view.components[ref])
        value=q['valueV']
        threshold=round(rail*1.5,9)
        check='RATING_UNKNOWN' if value is None else ('LOW_RATING' if value<threshold else 'RATING_SUFFICIENT')
        rows.append(dict(parent=parent,net=card['net'],at=on[0],pins=pins,ref=ref,
                         supplyPins=card['supplyPins'],railV=rail,thresholdV=threshold,
                         citation='E'+str(len(rows)+1),source=q,screen=check))
    return rows

def historical_trigger(verdict,rows):
    """Historical network-only claim. Never convert to per-device model attribution."""
    expected={r['screen'] for r in rows}
    if verdict=='RATING_SUFFICIENT':
        return expected!={'RATING_SUFFICIENT'}
    return verdict=='LOW_RATING' and 'LOW_RATING' not in expected
