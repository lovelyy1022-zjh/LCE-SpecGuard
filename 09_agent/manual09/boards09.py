"""Holdout generator. The label plan is independent of the review implementation."""
import random
from fixtures_steps import encode,shape

# Two 5 V inverters, then two 3.3 V receivers. Explicit injection on one of two links.
# (generic high and low device counts, serial listener count, pullup, high/low caps)
PLAN=[
    (2,2,1,"missing","ok","empty"),(3,2,1,"ok","bulk","ok"),
    (2,3,2,"bad","pair","small"),(3,3,2,"ok","empty","pair"),
    (4,2,1,"ok","bulk","pair"),(2,4,1,"missing","ok","ok"),
    (3,4,2,"bad","pair","bulk"),(4,3,2,"ok","empty","empty"),
    (2,5,1,"ok","ok","small"),(5,2,1,"bad","ok","ok"),
    (4,4,2,"missing","small","pair"),(5,3,2,"ok","ok","bulk"),
]
NAMES=[("SEND_DATA","RECEIVE_DATA"),("BIT_EMIT","BIT_CAPTURE"),("SHIFT_OUT","SHIFT_IN"),
       ("SER_TX","SER_RX"),("TRANSMIT_DATA","SAMPLE_DATA"),("FRAME_EMIT","FRAME_LATCH"),
       ("CLOCK_OUTPUT","CLOCK_INPUT"),("SIGNAL_GEN","SIGNAL_SENSE"),("WORD_TX","WORD_RX"),
       ("DATA_DRIVE","DATA_SAMPLE"),("PULSE_SOURCE","PULSE_DETECT"),("DATA_OUTPUT","DATA_INPUT")]
CAPS={"pair":["100nF","4.7uF"],"ok":["100nF"],"empty":[],"bulk":["10uF"],"small":["1nF"]}
PINS="1A 1Y 2A 2Y 3A 3Y GND 4Y 4A 5Y 5A 6Y 6A VCC".split()


def cases():
    result={}
    rng=random.Random(1222468)
    refs=iter(rng.sample(range(101,999),350))
    for i,((nh,nl,fan,bus,hi,lo),names) in enumerate(zip(PLAN,NAMES,strict=True)):
        components,labels,nets=[],[],{}
        h,l=[("5V","3V3"),("VBUS","VDD"),("USB5V","VCC")][i%3]
        power={h:[],l:[]}
        def add(kind,name,pkg,value=None):
            p=dict(designator=kind+str(next(refs)),name=name,footprint=pkg,value=value,pins=[])
            components.append(p)
            return p
        def pin(p,num,role,net):
            at=p["designator"]+"."+str(num)
            p["pins"].append(dict(pinNumber=str(num),pinName=role,net=net))
            if net:
                nets.setdefault(net,[]).append(at)
            return at
        def pair(family,net,src,sinks,risk):
            labels.append(dict(task="signal",family=family,net=net,driver=src,
                               receivers=sorted(sinks),exposed=sorted(sinks) if risk else [],
                               verdict="high_to_low" if risk else "no_high_to_low"))
        def serial_net():
            return "LINE"+str(next(refs))
        # Flip the designator ordering within each two-terminal group.
        def order(a,b,first):
            if (a["designator"]<b["designator"])!=first:
                a["designator"],b["designator"]=b["designator"],a["designator"]
        for j in range(2):
            defect=(i%2==j)
            tolerate=(not defect and i%3!=2)
            src_rail=h if defect or tolerate else l
            dst_rail=l if defect or tolerate else h
            d=add("U","SN74HC04DR","SOIC-14")
            r=add("U","SN74LVC04ADR" if tolerate else "SN74HC04DR","SOIC-14")
            order(d,r,((i//2+j)%2)==0)
            net=serial_net()
            outp=[2,4,6,8,10,12][(i+j)%6]
            inp=[1,3,5,9,11,13][(i+2*j)%6]
            endpoints=[]
            for p,rail,n in [(d,src_rail,outp),(r,dst_rail,inp)]:
                for k,role in enumerate(PINS,1):
                    wire=net if k==n else rail if k==14 else "GND" if k==7 or role.endswith("A") else None
                    at=pin(p,k,role,wire)
                    if k==n:
                        endpoints.append(at)
                    if k==14:
                        power[rail].append(at)
            pair("tolerant" if tolerate else "standard",net,endpoints[0],endpoints[1:],defect)
        high=[add("U","LOGIC","QFN") for _ in range(nh)]
        low=[add("U","LOGIC","QFN") for _ in range(nl)]
        # Balance true direction against both the displayed ordering and the voltage.
        a,b=(high[0],low[0]) if i%4 in (0,3) else (low[0],high[0])
        order(a,b,i%2==0)
        c,receivers=(high[1],low[-fan:]) if i%2 else (low[1],high[-fan:])
        if fan==1:
            order(c,receivers[0],i in (0,5,8))
        elif i==10:
            order(c,min(receivers,key=lambda r:r["designator"]),True)
        for rail,chips in [(h,high),(l,low)]:
            for p in chips:
                power[rail].append(pin(p,1,"VDD",rail))
                pin(p,2,"GND","GND")
        net=serial_net()
        pair("function",net,pin(a,3,names[0],net),[pin(b,3,names[1],net)],i%4 in (0,3))
        net=serial_net()
        pair("uart",net,pin(c,4,"TXD",net),[pin(r,4,"RXD",net) for r in receivers],bool(i%2))
        def passive(k,net,dest,val):
            p=add(k,"RES" if k=="R" else "MLCC",k+"0603",val)
            pin(p,1,"1",net)
            pin(p,2,"2",dest)
        net=("SCL" if i%2 else "SDA")+str(510+i)
        rail,devices=(h,high) if i%2 else (l,low)
        anchors=[pin(p,5,net[:3],net) for p in devices]
        if bus!="missing":
            passive("R",net,rail,"22k" if bus=="bad" else "4.7k")
        labels.append(dict(task="bus",family="bus",net=net,allowed=sorted(anchors),count=int(bus!="missing"),
                           verdict={"ok":"pass","bad":"bad_resistor","missing":"missing_pullup"}[bus]))
        for rail,cap in [(h,hi),(l,lo)]:
            for value in CAPS[cap]:
                passive("C",rail,"GND",value)
            labels.append(dict(task="power",family="power",net=rail,allowed=sorted(power[rail]),count=len(CAPS[cap]),
                               verdict="pass" if cap in ("ok","pair") else "missing_decoupling"))
        rng.shuffle(components)
        result[f"m{i+1:02d}"]=(dict(schemaVersion=1,components=components,
            nets=[dict(net=k,pins=sorted(v)) for k,v in sorted(nets.items())]),labels)
    return result
