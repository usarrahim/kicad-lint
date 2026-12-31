# Is the schematic read correctly?

kicad-lint reads `.kicad_sch` files itself, so it runs without KiCad. Every rule depends on
the connections it finds, so they are compared with KiCad's own netlist.

**Method.** The [open-schematics-graph](https://huggingface.co/datasets/beibeifeng/open-schematics-graph)
data set holds the nets of 2,651 open-source projects, exported with `kicad-cli 10.0.8`.
`research/check_netlist.py` reads the same schematics at the same commits and compares every
net pin by pin.

| | |
|---|---|
| Boards compared | 2,641 (10 are no longer available) |
| Boards with identical nets | 2,635 (99.77%) |
| Identical nets | 188,919 of 189,161 (99.87%) |
| Identical nets that also have the same name | 98.9% |
| Pins found | 606,539 of 606,539 |

**Known differences.** Six boards differ. Five of them pass buses between sheets in unusual
ways, for example with a bus group that names an alias nobody defined, or with a plain wire
that carries a bus from one sheet pin to another. The sixth has power symbols without a name.
KiCad lists their pins together as `<NO NET>`, kicad-lint keeps them apart.

**KiCad versions.** The files in the comparison were saved by KiCad 6 to 10. KiCad 5 files
have to be converted first: `kicad-cli sch upgrade`.

## Repeat it

```
python research/fetch_corpus.py
python research/check_netlist.py --tables <folder with the data set's parquet files>
```
