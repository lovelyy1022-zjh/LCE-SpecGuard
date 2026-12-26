# Independent repair inspection

Run from 09_agent with `python -B -X utf8 -m pytest -p no:cacheprovider -q witness09/test_inspector09.py`.

`inspector.inspect(damaged, saved, cards)` reads two pairs of EAGLE XML bytes. Pass in the damaged input and the actual re-read proposal. The signature accepts the board model cards for compatibility. The inspector uses no original design, label file, prior findings, simulator deck, or call back into the repair loop.

- Reject incomplete contact mappings, missing footprints, contradictory values or fixed library declarations including ratings after the value. Re-read the terminal geometry of inserted R/C devices. A new schematic terminal may also coincide with a single direct, unwired supply pin or an adjacent component pin that independently matches the device, footprint and mapped net. Every added PCB contact still requires a trace endpoint. Existing two-sided value changes require an explicit library value or two unchanged peers with the same product code and package. Compare the XML outside of the permitted edits, including the libraries and unaffected contacts. Only allow track edits that join the specific collinear gap detected on the input. Existing schematic net definitions and placement are preserved.
- Look for an unterminated branch even when a label remains. A second check catches isolated, unwired supply and ground symbols exactly one embedded capacitor pin pitch apart. These are bounded topology checks. Deliberate stubs and spare symbols can still require review.
- Return weak evidence in `concerns`. The local storage probe uses 5 mA over 100 ns with a 100 mV budget. A larger 0805/1206/1210 supply capacitor below the 20 mA, 5 µs, 200 mV charge budget is flagged when a smaller package is also used for decoupling and no large parallel reserve was found. These are generic engineering scenarios. They do not provide the intended capacitance.

## Development replay

The historical net09 candidate wrote 134 proposals. Using only the two pairs for inspection, followed by comparison to pre-existing scores, 124 equivalent proposals produced neither blocks nor concerns. Of 10 incomplete proposals, four had physical omissions after correcting other faults, one retained a resistor contradicting its fixed-value library, and five retained atypical supply capacitors. The first five were blocked. The remaining five raised concerns only. These cases were inspected during development and do not establish new-project performance.

Four missed omissions came from two underlying sites, each represented by a two-fault and a three-fault case. The measured counts refer to proposals, not independent boards. An empty block list alone does not imply that a proposal has passed electrical simulation, DRC or production review.