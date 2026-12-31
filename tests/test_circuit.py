import pytest

from circuits import circuit, design
from kicad_lint.circuit import Circuit
from kicad_lint.kinds import Kind


def titles(nets) -> set[str]:
    return {net.title for net in nets}


def test_knows_grounds_and_supplies() -> None:
    c = circuit(
        "U1 SHT31 VDD=+3V3 GND=GND SDA=SDA SCL=SCL\nU2 X VDD=VCC_IO GND=AGND EN=3V3_EN\n"
        "C1 100nF VCC_IO GND"
    )
    kinds = {net.title: (c.is_ground(net), c.is_supply(net)) for net in c.design.nets}
    assert kinds == {
        "+3V3": (False, True),
        "GND": (True, False),
        "SDA": (False, False),
        "SCL": (False, False),
        "VCC_IO": (False, True),
        "AGND": (True, False),
        "3V3_EN": (False, False),
    }


def test_a_power_symbol_with_an_unknown_name_is_ground_if_a_ground_pin_is_on_it() -> None:
    drawn = design("U1 X VDD=+3V3 GND=FG\nU2 X VDD=+3V3 GND=SIGNAL\nR1 1k FG SIGNAL")
    drawn.net("FG").power_names = frozenset({"FG"})
    c = Circuit(drawn)
    assert c.is_ground(drawn.net("FG"))
    assert not c.is_ground(drawn.net("SIGNAL"))


def test_unnamed_nets_get_their_role_from_the_pins() -> None:
    c = circuit("U1 A VDD=$1 GND=$2\nU2 B VDD=$1 GND=$2\nC1 100nF $1 $2")
    assert c.is_supply(c.design.nets[0])
    assert c.is_ground(c.design.nets[1])


def test_voltages_spread_through_ferrites_and_fuses() -> None:
    c = circuit("FB1 600R +3V3 VDDA\nF1 1A +12V VIN\nR1 0 VIN VMOT\nR2 10k +12V SENSE")
    volts = {net.title: c.voltage(net) for net in c.design.nets}
    assert volts == {"+3V3": 3.3, "VDDA": 3.3, "+12V": 12, "VIN": 12, "VMOT": 12, "SENSE": None}


def test_fixed_regulator_sets_the_voltage_of_its_output() -> None:
    c = circuit("U1 AMS1117-3.3 GND=GND VO=VCC VI=+5V\nC1 10uF VCC GND")
    assert c.voltage(c.design.net("VCC")) == 3.3


def test_the_user_can_set_voltages() -> None:
    c = circuit("R1 10k VBAT GND\nC1 1uF VBAT GND", voltages={"vbat": 4.2})
    assert c.voltage(c.design.net("VBAT")) == 4.2


@pytest.mark.parametrize(
    ("text", "net", "volts", "words"),
    [
        ("R1 10k +5V A", "+5V", 5.0, "5 V"),
        ("J1 USB_B_Micro VBUS=VBUS D+= D-= GND=GND", "VBUS", 5.0, "5 V from USB"),
        ("J1 USB_B_Micro VBUS=$1 GND=GND\nF1 500mA $1 VIN", "VIN", 5.0, "5 V from USB"),
        (
            "U1 MCP73831-2-OT VDD=+5V VSS=GND VBAT=CELL STAT=",
            "CELL",
            4.2,
            "up to 4.2 V from a lithium cell",
        ),
    ],
)
def test_knows_where_a_voltage_comes_from(text: str, net: str, volts: float, words: str) -> None:
    c = circuit(text)
    source = c.source(c.design.net(net))
    assert source is not None
    assert (source.volts, source.text, source.exact) == (volts, words, words == "5 V")


def test_usb_power_delivery_can_give_any_voltage() -> None:
    c = circuit("J1 USB_C_Receptacle VBUS=VBUS CC1=A CC2=B GND=GND\nU1 CH224K VDD=X CC1=A CC2=B")
    assert c.source(c.design.net("VBUS")) is None


def test_the_voltage_of_usb_stays_on_its_rail() -> None:
    c = circuit(
        "J1 USB_B_Micro VBUS=VBUS GND=GND\nF1 500mA VBUS VIN\nSW1 on VBUS B\nNT1 tie GND SHIELD"
    )
    sources = {net.title: c.source(net) for net in c.design.nets}
    volts = {name: source.volts if source else None for name, source in sources.items()}
    assert volts == {"VBUS": 5, "VIN": 5, "B": None, "GND": 0, "SHIELD": 0}


def test_pulls_add_up_the_resistors() -> None:
    c = circuit("R1 1k SDA $1\nR2 10k $1 +3V3\nR3 100k SDA GND\nSW1 reset SDA GND")
    sda = c.design.net("SDA")
    assert sorted((net.title, ohms) for net, ohms in c.pulls(sda)) == [
        ("+3V3", 11_000),
        ("GND", 100_000),
    ]


def test_a_switch_is_a_pull_only_on_request() -> None:
    c = circuit("SW1 reset EN GND")
    en = c.design.net("EN")
    assert c.pulls(en) == []
    assert titles(net for net, _ in c.pulls(en, switches=True)) == {"GND"}


def test_line_follows_small_resistors_only() -> None:
    c = circuit("R1 22 A B\nR2 0 B C\nR3 10k C D\nR4 100 C +3V3")
    assert titles(c.line(c.design.net("A"))) == {"A", "B", "C"}


def test_tied_stops_at_real_resistors() -> None:
    c = circuit("FB1 600R A B\nNT1 tie B C\nR1 0R C D\nR2 1 D E")
    assert titles(c.tied(c.design.net("A"))) == {"A", "B", "C", "D"}


def test_parts_that_are_not_fitted_do_not_count() -> None:
    c = circuit("R1 4.7k SDA +3V3\nU1 X SDA=SDA GND=GND")
    c.design.part("R1").fitted = False
    again = Circuit(c.design)
    assert again.pulls(again.design.net("SDA")) == []
    assert [pin.part.ref for pin in again.pins(again.design.net("SDA"))] == ["U1"]


@pytest.mark.parametrize(
    ("text", "output", "switch", "feedback", "fixed"),
    [
        ("U1 AMS1117-3.3 GND=GND VO=+3V3 VI=+5V", "+3V3", None, None, 3.3),
        ("U1 TPS54331 VIN=+12V GND=GND SW=$1 FB=$2\nL1 10uH $1 +5V", "+5V", "SW", "FB", None),
        ("U1 MT3608 VIN=+5V GND=GND SW=$1 FB=$2 EN=+5V\nL1 22uH +5V $1", None, "SW", "FB", None),
        ("U1 LM2596S-5 VIN=+12V GND=GND OUT=$1 FB=+5V\nL1 33uH $1 +5V", "+5V", "OUT", "FB", 5.0),
    ],
)
def test_regulators(text, output, switch, feedback, fixed) -> None:
    (regulator,) = circuit(text).regulators
    assert titles(regulator.outputs) == ({output} if output else set())
    assert (regulator.switch.name if regulator.switch else None) == switch
    assert (regulator.feedback.name if regulator.feedback else None) == feedback
    assert regulator.fixed == fixed


def test_other_chips_are_no_regulators() -> None:
    assert circuit("U1 LM358 V+=+5V V-=GND OUT=A IN=B\nU2 74HC04 VCC=+5V GND=GND").regulators == []


def test_resistor_arrays_are_split() -> None:
    c = circuit("RN1 10k R1.1=A R2.1=B R1.2=C R2.2=D")
    assert [(e.a.net.title, e.b.net.title, e.value) for e in c.elements] == [
        ("A", "C", 10_000),
        ("B", "D", 10_000),
    ]


def test_array_with_a_common_pin() -> None:
    c = circuit("RN1 4.7k common=+3V3 R1=SDA R2=SCL")
    assert titles(net for net, _ in c.pulls(c.design.net("SDA"))) == {"+3V3"}


def test_feed_through_capacitors_are_a_ferrite_and_capacitors() -> None:
    c = circuit("C1 Device:C_Feedthrough!1uF 1=+3V3 2=GND 3=VDDA\nU1 X VDD=VDDA GND=GND")
    assert titles(c.tied(c.design.net("VDDA"))) == {"VDDA", "+3V3"}
    assert c.capacitors_to_ground([c.design.net("VDDA")])


def test_only_single_diodes_have_a_direction() -> None:
    c = circuit("D1 1N4148 A B\nD2 BAV99 A=X K=Y AK=Z")
    one, *rest = [e for e in c.elements if e.kind is Kind.DIODE]
    assert one.oriented
    assert (one.a.net.title, one.b.net.title) == ("A", "B")
    assert not any(e.oriented for e in rest)


@pytest.mark.parametrize(
    ("value", "volts"),
    [
        ("10uF/25V", 25),
        ("100nF 50V X7R", 50),
        ("2u2", None),
        ("10uF", None),
        ("4V7 supercap", None),
    ],
)
def test_capacitor_ratings(value: str, volts: float | None) -> None:
    c = circuit(f"C1 {value.replace(' ', '_')} A B")
    assert c.rating(c.design.part("C1")) == volts


def test_two_names_on_one_net() -> None:
    c = circuit("R1 1k +3V3|+5V GND\nR2 1k +3V3|VCC GND\nR3 1k +5V|GND A\nR4 1k +5V|VUSB_5V A")
    assert [
        c.shorted_names(net) for net in c.design.nets if len(net.labels | net.power_names) > 1
    ] == [
        ["+3V3", "+5V"],
        [],
        ["GND", "+5V"],
        [],
    ]
