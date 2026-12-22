"""Synthetic direct links. Expected driver and direction are specified before review."""
import random
from fixtures_steps import encode, shape

# High and low IC indices are 0..2 and 3..5 respectively. Expected risk is specified per link.
# UART source, UART sinks, risk. SPI controller, peripheral, pin, risk. Functional source, sink, risk.
LINKS = [
    (0,[3],1, 0,4,"MOSI",1, 3,1,0),
    (3,[0,1],0, 4,1,"SCK",0, 0,5,1),
    (0,[1,4],1, 1,3,"MISO",0, 5,2,0),
    (4,[3],0, 5,0,"MISO",1, 1,3,1),
    (3,[0],0, 0,1,"MOSI",0, 1,4,1),
    (1,[3,4,5],1, 3,2,"MISO",1, 4,0,0),
    (2,[0,1],0, 1,4,"SCK",1, 5,3,0),
    (0,[3,1,2],1, 5,3,"MISO",0, 2,4,1),
    (0,[3,4],1, 2,4,"MOSI",1, 4,2,0),
    (4,[0,5],0, 4,0,"MOSI",0, 1,3,1),
    (1,[0,2,4],1, 5,2,"MISO",1, 0,1,0),
    (5,[3,4,0],0, 3,1,"SCK",0, 1,5,1),
]
ALIASES = [("SEND","RECEIVE"),("EMIT","CAPTURE"),("PUBLISH","LISTEN"),
           ("CLOCK_GEN","CLOCK_SENSE"),("TRANSMIT","RECEIVE"),("SERIAL_TX","SERIAL_RX"),
           ("DATA_SEND","DATA_LATCH"),("CLK_SRC","CLK_DST"),("PULSE_GEN","PULSE_READ"),
           ("SERIAL_SEND","SERIAL_RECV"),("STREAM_OUT","STREAM_IN"),("FRAME_SEND","FRAME_RECV")]
# Bus members, pull-up, high and low rail capacitors. Named conditions specify labels separately.
PARTS = [
    ([0,1],"none","ok","empty"), ([3,4,5],"ok","bulk","ok"),
    ([0,2],"large","two","ok"), ([3,5],"ok","empty","small"),
    ([0,1,2],"wrong","ok","two"), ([4,5],"ok","small","empty"),
    ([3,4,5],"none","bulk","ok"), ([0,1],"ok","ok","bulk"),
    ([3,4],"large","empty","two"), ([0,1,2],"ok","two","small"),
    ([0,2],"none","ok","ok"), ([3,4,5],"ok","bulk","empty"),
]
CAPS = {"ok":["100nF"], "empty":[], "bulk":["10uF"], "small":["1nF"], "two":["22uF","47nF"]}


def cases():
    rng=random.Random(2091222)
    refs=iter(rng.sample(range(100,990),220))
    result={}
    for i,(link,parts,aliases) in enumerate(zip(LINKS,PARTS,ALIASES,strict=True),1):
        tx,rx,t,master,slave,spi,s,sender,sink,u=link
        group,bus,hi,lo=parts
        rails=[("5V","3V3"),("VBUS","VDD"),("USB5V","VCC")][i%3]
        components,nets,labels=[],{},[]
        numbers=[iter(rng.sample(range(1,25),24)) for _ in range(6)]
        def part(k,model,package,value=None):
            obj=dict(designator=k+str(next(refs)),name=model,footprint=package,value=value,pins=[])
            components.append(obj)
            return obj
        def pin(obj,n,name,net):
            obj["pins"].append(dict(pinNumber=str(n),pinName=name,net=net))
            at=obj["designator"]+"."+str(n)
            nets.setdefault(net,[]).append(at)
            return at
        chips=[part("U","LOGIC","QFN") for _ in range(6)]
        def attach(j,name,net):
            return pin(chips[j],next(numbers[j]),name,net)
        def passive(kind,net,other,value):
            p=part(kind,"RES" if kind=="R" else "MLCC",kind+"0603",value)
            one,two=rng.sample([1,2],2)
            pin(p,one,str(one),net)
            pin(p,two,str(two),other)
        power=[]
        for j in range(6):
            rail=rails[j//3]
            power.append(attach(j,"VDD",rail))
            attach(j,"GND","GND")
        chips[master]["otherProperty"]=dict(spiRole="controller")
        chips[slave]["otherProperty"]=dict(spiRole="peripheral")
        def wire(kind,a,bs,out,inp,risk):
            net="LINK"+str(next(refs))
            driver=attach(a,out,net)
            sinks=[attach(b,inp,net) for b in bs]
            exposed=[at for b,at in zip(bs,sinks) if a<3 and b>=3]
            assert bool(exposed)==bool(risk)
            labels.append(dict(task="signal",family=kind,net=net,driver=driver,
                               receivers=sorted(sinks),exposed=sorted(exposed),
                               verdict="high_to_low" if risk else "no_high_to_low"))
        wire("uart",tx,rx,"TXD","RXD",t)
        a,b=(slave,master) if spi=="MISO" else (master,slave)
        wire("spi",a,[b],spi,spi,s)
        wire("function",sender,[sink],aliases[0],aliases[1],u)
        net=("SCL" if i%2 else "SDA")+str(i+300)
        ats=[attach(j,net[:3],net) for j in group]
        if bus!="none":
            passive("R",net,rails[group[0]//3] if bus!="wrong" else "GND","22k" if bus=="large" else "4.7k")
        labels.append(dict(task="bus",family="bus",net=net,allowed=sorted(ats),count=int(bus!="none"),
                           verdict={"ok":"pass","none":"missing_pullup","large":"bad_resistor","wrong":"bad_resistor"}[bus]))
        for n,state in enumerate([hi,lo]):
            for val in CAPS[state]:
                passive("C",rails[n],"GND",val)
            labels.append(dict(task="power",family="power",net=rails[n],allowed=sorted(power[n*3:n*3+3]),
                               count=len(CAPS[state]),verdict="pass" if state in ("ok","two") else "missing_decoupling"))
        rng.shuffle(components)
        board=dict(schemaVersion=1,components=components,
                   nets=[dict(net=k,pins=sorted(v)) for k,v in sorted(nets.items())])
        result[f"j{i:02d}"]=board,labels
    return result
