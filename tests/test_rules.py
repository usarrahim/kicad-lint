"""One wrong and one right circuit for every rule, and special cases that caused false alarms."""

from __future__ import annotations

import pytest

from circuits import circuit
from kicad_lint.finding import Finding
from kicad_lint.rules import RULES

# A 5 V connector and a 3.3 V regulator with its capacitors.
SUPPLY = """
J1 Conn_01x02 1=+5V 2=GND
U1 AMS1117-3.3 GND=GND VO=+3V3 VI=+5V
C1 10uF +5V GND
C2 22uF +3V3 GND
"""
# A microcontroller that needs nothing else.
MCU = SUPPLY + "U2 MCU_ST:STM32G030F6 VDD=+3V3 VSS=GND {}\n"
SENSOR = "VDD=+3V3 GND=GND"


def buck(chip: str, pins: str = "", above: str = "100k", below: str = "13.3k") -> str:
    """A step-down converter from 12 V to 5 V. The divider fits a reference of 0.6 V."""
    return f"""
J1 Conn_01x02 1=+12V 2=GND
U1 {chip} VIN=+12V GND=GND SW=$sw FB=$fb {pins}
C1 10uF/25V +12V GND
L1 10uH $sw +5V
C2 47uF +5V GND
R1 {above} +5V $fb
R2 {below} $fb GND
"""


ESP32 = SUPPLY + (
    "U2 RF_Module:ESP32-WROOM-32E VDD=+3V3 GND=GND EN={} IO0=$boot IO12={} IO34={} SD2=!sd2"
    " IO13= IO14= IO25= IO26= IO27=\n"
    "R9 10k +3V3 $boot\nSW9 BOOT $boot GND\n"
)
ESP32_ENABLE = "R8 10k +3V3 EN\nC8 1uF EN GND\n"


BUCK = buck("TPS54202", "BOOT=$boot") + "C3 100nF $boot $sw"

STEP_UP = """
J1 Conn_01x02 1=+5V 2=GND
U1 MT3608 IN=+5V EN=+5V GND=GND SW=$sw FB=$fb
C1 22uF +5V GND
L1 22uH +5V $sw
C2 22uF/25V +12V GND
R1 191k +12V $fb
R2 10k $fb GND
"""


CHARGER = """
J1 Conn_01x02 1=+5V 2=GND
J2 Conn_01x02 1=BAT+ 2=GND
U2 TP4056 VCC=+5V GND=GND PROG=$prog BAT=BAT+ CE=+5V TEMP=GND CHRG:output= STDBY:output=
C1 10uF +5V GND
C2 10uF BAT+ GND
{}
"""


# A transistor that switches a lamp of 5 V.
LAMP = SUPPLY + "U2 MCU_ST:STM32G030F6 VDD=+3V3 VSS=GND PA0=PWM\nR3 1k PWM $b\nR4 47 +5V $load\n"


# A sensor on a battery, behind a P-channel MOSFET.
PROTECTED = """
J1 Conn_01x02 1=BATT_IN 2=GND
Q1 AO3401A@SOT-23 {}
C1 10uF VBAT GND
U1 SHT31 VDD=VBAT VSS=GND
{}
"""


def esp32(en: str = "EN", io12: str = "", io34: str = "", sd2: str = "") -> str:
    return ESP32.format(en, io12, io34).replace("!sd2", sd2) + ESP32_ENABLE


USB_ROWS = (
    "J2 USB_C_Receptacle_USB2.0_16P VBUS=+5V GND=GND CC1=$1 CC2=$2"
    " D+#A6={} D-#A7={} D+#B6={} D-#B7={}\nR1 5.1k $1 GND\nR2 5.1k $2 GND"
)
CRYSTAL = (
    SUPPLY
    + "Y1 Device:Crystal_GND24!24MHz@Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm 1={} 2={} 3={} 4={}\n"
    "C5 18pF XI GND\nC6 18pF XO GND"
)


def stm32(name: str, pins: str) -> str:
    return SUPPLY + f"U2 MCU_ST:{name} VDD=+3V3 VSS=GND {pins}\n"


# The I²C pins of two types. PB6 is a clock pin only on the first one.
F405_I2C = "PB6[I2C1_SCL,USART1_TX]={} PB7[I2C1_SDA,USART1_RX]={} PB8[CAN1_RX,I2C1_SCL]="
G431_I2C = "PB6[USART1_TX]={} PB7[I2C1_SDA]={} PB8[I2C1_SCL]= PA13[I2C1_SCL,SYS_JTMS-SWDIO]="


def rp2040(testen: str = "GND", plus: str = "$dp", extra: str = "") -> str:
    return (
        SUPPLY
        + f"U2 MCU_RaspberryPi:RP2040 IOVDD=+3V3 GND=GND TESTEN={testen} USB_DP={plus} USB_DM=$dm"
        " GPIO0..GPIO29= QSPI0..QSPI15=\n"
        "R3 27 $dp D+\nR4 27 $dm D-\nJ2 USB_B_Micro VBUS=+5V D+=D+ D-=D- GND=GND\n" + extra
    )


# rule: (severity, text in the message, wrong circuit, right circuit)
CASES: dict[str, tuple[str, str, str, str]] = {
    "no-supply": (
        "error",
        "Nothing feeds +3.3V, the supply of U2. There is also +3V3, which has a source.",
        SUPPLY + "U2 SHT31 VDD=+3.3V VSS=GND\nC3 100nF +3.3V GND",
        SUPPLY + "U2 SHT31 VDD=+3V3 VSS=GND\nC3 100nF +3V3 GND",
    ),
    "shorted-rails": (
        "error",
        "+3V3 and +5V are the same net.",
        SUPPLY.replace("+5V", "+3V3|+5V") + "R1 10k +3V3 GND",
        SUPPLY + "R1 10k +3V3 GND",
    ),
    "swapped-supply": (
        "error",
        "U2 pin 2 (VSS) is a ground pin, but it is on +3V3.",
        SUPPLY + "U2 SHT31 VDD=+3V3 VSS=+3V3",
        SUPPLY + "U2 SHT31 VDD=+3V3 VSS=GND",
    ),
    "regulator-voltage": (
        "error",
        "U1 (AMS1117-5.0) gives 5 V, but feeds +3V3.",
        SUPPLY.replace("AMS1117-3.3", "AMS1117-5.0"),
        SUPPLY,
    ),
    "regulator-capacitors": (
        "error",
        "No capacitor at the output of U1 (AMS1117-3.3).",
        SUPPLY.replace("C2 22uF +3V3 GND", "R1 1k +3V3 GND"),
        SUPPLY,
    ),
    "missing-decoupling": (
        "warning",
        "No capacitor from VDDA, the supply of U2, to ground.",
        SUPPLY + "U2 ADS1115 VDD=VDDA GND=GND\nR1 10 +3V3 VDDA",
        SUPPLY + "U2 ADS1115 VDD=VDDA GND=GND\nR1 10 +3V3 VDDA\nC3 100nF VDDA GND",
    ),
    "split-ground": (
        "warning",
        "AGND and GND are never connected, but U2 uses both.",
        SUPPLY + "U2 ADS1256 DVDD=+3V3 AGND=AGND DGND=GND",
        SUPPLY + "U2 ADS1256 DVDD=+3V3 AGND=AGND DGND=GND\nNT1 tie AGND GND",
    ),
    "wrong-rail": (
        "error",
        "U2 pin 1 (3V3) is meant for 3.3 V, but it is on +5V (5 V).",
        SUPPLY + "U2 RF_Module:ESP-01 3V3=+5V GND=GND",
        SUPPLY + "U2 RF_Module:ESP-01 3V3=+3V3 GND=GND",
    ),
    "i2c-pull-up": (
        "warning",
        "SDA and SCL between U2, U3 and U4 have no pull-up.",
        MCU.format("PB6=SCL PB7=SDA")
        + f"U3 SHT31 {SENSOR} SDA=SDA SCL=SCL\nU4 BMP280 {SENSOR} SDA=SDA SCL=SCL",
        MCU.format("PB6=SCL PB7=SDA")
        + f"U3 SHT31 {SENSOR} SDA=SDA SCL=SCL\nR1 4.7k +3V3 SDA\nR2 4.7k +3V3 SCL",
    ),
    "swapped-lines": (
        "error",
        "SDA and SCL are swapped between U3 and U4.",
        SUPPLY + f"U3 SHT31 {SENSOR} SDA=A SCL=B\nU4 BMP280 {SENSOR} SDA=B SCL=A\n"
        "R1 4.7k +3V3 A\nR2 4.7k +3V3 B",
        SUPPLY + f"U3 SHT31 {SENSOR} SDA=A SCL=B\nU4 BMP280 {SENSOR} SDA=A SCL=B\n"
        "R1 4.7k +3V3 A\nR2 4.7k +3V3 B",
    ),
    "swapped-label": (
        "error",
        "I2C1_SDA goes to U3 pin 4 (SCL), which is the SCL pin.",
        MCU.format("PB6=I2C1_SDA") + f"U3 SHT31 {SENSOR} SDA= SCL=I2C1_SDA\nR1 4.7k +3V3 I2C1_SDA",
        MCU.format("PB6=I2C1_SDA") + f"U3 SHT31 {SENSOR} SDA=I2C1_SDA SCL=\nR1 4.7k +3V3 I2C1_SDA",
    ),
    "i2c-address": (
        "error",
        "U3 and U4 (TMP102) are on the same I²C bus with the same address pins.",
        SUPPLY + f"U3 TMP102 {SENSOR} SDA=SDA SCL=SCL ADD0=GND\n"
        f"U4 TMP102 {SENSOR} SDA=SDA SCL=SCL ADD0=GND\nR1 4.7k +3V3 SDA\nR2 4.7k +3V3 SCL",
        SUPPLY + f"U3 TMP102 {SENSOR} SDA=SDA SCL=SCL ADD0=GND\n"
        f"U4 TMP102 {SENSOR} SDA=SDA SCL=SCL ADD0=+3V3\nR1 4.7k +3V3 SDA\nR2 4.7k +3V3 SCL",
    ),
    "swapped-uart": (
        "error",
        "U2 pin 3 (TXD) and U3 pin 3 (TXD) are both outputs, on TX.",
        SUPPLY + f"U2 CP2102N {SENSOR} TXD:output=TX RXD=RX\nU3 SIM800L {SENSOR} TXD=TX RXD=RX",
        SUPPLY + f"U2 CP2102N {SENSOR} TXD:output=TX RXD=RX\nU3 SIM800L {SENSOR} TXD=RX RXD=TX",
    ),
    "open-drain": (
        "warning",
        "U2 pin 3 (ALERT) can only pull low, and nothing pulls ALERT up.",
        SUPPLY + f"U2 TMP112 {SENSOR} ALERT:open_collector=ALERT\nU3 74LVC1G08 {SENSOR} A=ALERT",
        SUPPLY + f"U2 TMP112 {SENSOR} ALERT:open_collector=ALERT\nU3 74LVC1G08 {SENSOR} A=ALERT\n"
        "R1 10k +3V3 ALERT",
    ),
    "divider-voltage": (
        "error",
        "U2 pin 3 (PA0) gets 6 V from the divider on SENSE, but the chip runs on 3.3 V.",
        MCU.format("PA0=SENSE") + "J2 Conn_01x02 1=+12V 2=GND\nR1 10k +12V SENSE\nR2 10k SENSE GND",
        MCU.format("PA0=SENSE") + "J2 Conn_01x02 1=+12V 2=GND\nR1 47k +12V SENSE\nR2 10k SENSE GND",
    ),
    "floating-input": (
        "warning",
        "U3 (SN74HC595): nothing is connected to the input 5 (SRCLR). CMOS inputs must not be",
        MCU.format("PA5=CLK PA7=DATA")
        + "U3 SN74HC595 VCC=+3V3 GND=GND SER=DATA SRCLK=CLK SRCLR= RCLK=CLK OE=GND QH:output=",
        MCU.format("PA5=CLK PA7=DATA")
        + "U3 SN74HC595 VCC=+3V3 GND=GND SER=DATA SRCLK=CLK SRCLR=+3V3 RCLK=CLK OE=GND QH:output=",
    ),
    "led-resistor": (
        "error",
        "Nothing limits the current through LED1, between +3V3 and GND.",
        SUPPLY + "LED1 red +3V3 GND",
        SUPPLY + "LED1 red +3V3 $led\nR1 1k $led GND",
    ),
    "reversed-polarity": (
        "error",
        "D1 conducts from +5V straight to GND.",
        SUPPLY + "D1 SMAJ5.0A +5V GND",
        SUPPLY + "D1 SMAJ5.0A GND +5V",
    ),
    "shorted-part": (
        "warning",
        "C3 has both pins on GND, so it does nothing.",
        SUPPLY + "C3 100nF GND GND",
        SUPPLY + "C3 100nF +3V3 GND",
    ),
    "base-resistor": (
        "warning",
        "U2 pin 3 (PA0) drives the base of Q1 without a resistor.",
        MCU.format("PA0=BUZZER") + "Q1 Q_NPN_BEC B=BUZZER E=GND C=$c\nR1 100 +5V $c",
        MCU.format("PA0=BUZZER") + "Q1 Q_NPN_BEC B=$b E=GND C=$c\nR1 100 +5V $c\nR2 1k BUZZER $b",
    ),
    "flyback-diode": (
        "warning",
        "Q1 switches K1, but no diode is across the coil.",
        MCU.format("PA0=RELAY") + "Q1 Q_NMOS_GSD G=RELAY S=GND D=$coil\nK1 G5V-1 +5V $coil\n"
        "R1 10k RELAY GND",
        MCU.format("PA0=RELAY") + "Q1 Q_NMOS_GSD G=RELAY S=GND D=$coil\nK1 G5V-1 +5V $coil\n"
        "R1 10k RELAY GND\nD1 1N4148 $coil +5V",
    ),
    "high-side-gate": (
        "error",
        "Q1 cannot turn off: its source is on +12V (12 V)",
        MCU.format("PA0:output=LOAD_EN") + "J2 Conn_01x02 1=+12V 2=$out\n"
        "Q1 Q_PMOS_GSD G=LOAD_EN S=+12V D=$out\nR1 10k +12V LOAD_EN",
        MCU.format("PA0:output=LOAD_EN") + "J2 Conn_01x02 1=+12V 2=$out\n"
        "Q1 Q_PMOS_GSD G=$g S=+12V D=$out\nR1 10k +12V $g\nQ2 Q_NMOS_GSD G=LOAD_EN S=GND D=$g",
    ),
    "capacitor-rating": (
        "error",
        "C3 is rated for 6.3 V, but has 12 V across it.",
        "J1 Conn_01x02 1=+12V 2=GND\nC3 10uF/6.3V_X5R +12V GND",
        "J1 Conn_01x02 1=+12V 2=GND\nC3 10uF/25V_X5R +12V GND",
    ),
    "tvs-voltage": (
        "error",
        "D1 (SMAJ12A) stands off 12 V, but it is on a 24 V rail.",
        "J1 Conn_01x02 1=+24V 2=GND\nD1 SMAJ12A GND +24V",
        "J1 Conn_01x02 1=+24V 2=GND\nD1 SMAJ26A GND +24V",
    ),
    "wrong-pinout": (
        "error",
        "Q1 (MMBT3904): pins 1, 2, 3 are base, collector, emitter in the symbol, but base, "
        "emitter, collector in the package SOT-23.",
        LAMP + "Q1 MMBT3904@SOT-23 B=$b C=$load E=GND",
        LAMP + "Q1 MMBT3904@SOT-23 B=$b E=GND C=$load",
    ),
    "reversed-transistor": (
        "error",
        "Q1 (AO3400A): the drain is on GND and the source on Net-(load). The diode inside",
        LAMP + "Q1 AO3400A@SOT-23 G=PWM S=$load D=GND",
        LAMP + "Q1 AO3400A@SOT-23 G=PWM S=GND D=$load",
    ),
    "polarity-protection": (
        "error",
        "Q1 (AO3401A) does not protect against reversed polarity: its source is at the input",
        PROTECTED.format("G=GND S=BATT_IN D=VBAT", ""),
        PROTECTED.format("G=GND S=VBAT D=BATT_IN", ""),
    ),
    "wrong-transistor": (
        "error",
        "Q1: BC338 is an NPN transistor, but its symbol Q_PNP_CBE is another type.",
        LAMP + "Q1 Transistor_BJT:Q_PNP_CBE!BC338 C=$load B=$b E=GND",
        LAMP + "Q1 Transistor_BJT:Q_NPN_CBE!BC338 C=$load B=$b E=GND",
    ),
    "gate-drive": (
        "info",
        "Q1 (IRLB8721) may not switch on fully. U2 drives the gate, so the gate gets 3.3 V at "
        "most. The on-resistance is only given for 4.5 V and more.",
        LAMP + "Q1 IRLB8721 G=PWM D=$load S=GND",
        LAMP + "Q1 AO3400A G=PWM D=$load S=GND",
    ),
    "bootstrap-capacitor": (
        "error",
        "U1 pin 5 (BOOT) has no capacitor to U1 pin 3 (SW).",
        buck("TPS54202", "BOOT="),
        BUCK,
    ),
    "missing-inductor": (
        "error",
        "U1 pin 3 (SW) is a switch output, but no inductor is connected to it.",
        BUCK.replace("L1 10uH $sw +5V", "R3 0 $sw +5V"),
        BUCK,
    ),
    "catch-diode": (
        "error",
        "No diode at U1 pin 3 (SW).",
        buck("LM2596S-ADJ", above="3.09k", below="1k"),
        buck("LM2596S-ADJ", above="3.09k", below="1k") + "D1 SS34 GND $sw",
    ),
    "supply-voltage": (
        "error",
        "U2 (W25Q32JVSS) gets 5 V at VCC, but the absolute maximum is 4.6 V.",
        SUPPLY + "U2 W25Q32JVSS VCC=+5V GND=GND",
        SUPPLY + "U2 W25Q32JVSS VCC=+3V3 GND=GND",
    ),
    "feedback-divider": (
        "error",
        "U1 (TPS54202) is set to 3.71 V by its feedback resistors, but the rail is called +5V.",
        buck("TPS54202", "BOOT=$boot", above="52.3k", below="10k") + "C3 100nF $boot $sw",
        BUCK,
    ),
    "regulator-headroom": (
        "warning",
        "U1 (AMS1117-3.3) should make 3.3 V, but its input gets 4.2 V. It needs 4.6 V",
        SUPPLY.replace("+5V", "+4.2V"),
        SUPPLY,
    ),
    "pin-voltage": (
        "warning",
        "U3 (MCP4725): SDA and SCL are pulled up to +5V (5 V), but the absolute maximum there is "
        "3.6 V.",
        MCU.format("PB6=SCL PB7=SDA") + f"U3 MCP4725 {SENSOR} SDA=SDA SCL=SCL\n"
        "R1 4.7k +5V SDA\nR2 4.7k +5V SCL",
        MCU.format("PB6=SCL PB7=SDA") + f"U3 MCP4725 {SENSOR} SDA=SDA SCL=SCL\n"
        "R1 4.7k +3V3 SDA\nR2 4.7k +3V3 SCL",
    ),
    "logic-level": (
        "warning",
        "U3 pin 4 (ECHO) of the HC-SR04 goes up to 5 V, but U2 pin 6 (IO34) takes at most 3.6 V.",
        esp32(io34="ECHO") + "U3 HC-SR04 VCC=+5V GND=GND TRIG= ECHO=ECHO",
        esp32(io34="$x") + "U3 HC-SR04 VCC=+5V GND=GND TRIG= ECHO=ECHO\n"
        "R1 1k ECHO $x\nR2 2k $x GND",
    ),
    "usb-c-cc": (
        "error",
        "The CC pins of J2 are open, so a USB-C charger gives no power.",
        "J2 USB_C_Receptacle VBUS=+5V GND=GND CC1= CC2=\nC1 10uF +5V GND",
        "J2 USB_C_Receptacle VBUS=+5V GND=GND CC1=$1 CC2=$2\nC1 10uF +5V GND\n"
        "R1 5.1k $1 GND\nR2 5.1k $2 GND",
    ),
    "crystal-capacitors": (
        "warning",
        "Y1 has no load capacitor on Net-(x1) and Net-(x2).",
        MCU.format("PF0=$x1 PF1=$x2") + "Y1 8MHz $x1 $x2",
        MCU.format("PF0=$x1 PF1=$x2") + "Y1 8MHz $x1 $x2\nC3 18pF $x1 GND\nC4 18pF $x2 GND",
    ),
    "crystal-pins": (
        "error",
        "XI and XO go to pads 2 and 4 of Y1. Those are the case: the quartz is between pads 1 and"
        " 3.",
        CRYSTAL.format("GND", "XI", "GND", "XO"),
        CRYSTAL.format("XI", "GND", "XO", "GND"),
    ),
    "esp32-enable": (
        "error",
        "U2 pin 3 (EN) has no pull-up, so the chip may not start.",
        esp32(en="$en") + "C5 1uF $en GND",
        esp32(),
    ),
    "esp32-strapping": (
        "error",
        "U2 pin 5 (IO12) is held high at reset: the flash gets 1.8 V instead of 3.3 V",
        esp32(io12="BUTTON") + "R1 10k +3V3 BUTTON\nSW1 button BUTTON GND",
        esp32(io12="BUTTON") + "R1 10k BUTTON GND\nSW1 button BUTTON +3V3",
    ),
    "esp32-input-only": (
        "error",
        "U2 pin 6 (IO34) cannot drive Q1 pin 1 (G): this pin is an input only.",
        esp32(io34="FAN") + "Q1 Q_NMOS_GSD G=FAN S=GND D=$fan\nJ2 Conn_01x02 1=+5V 2=$fan",
        esp32(io34="VOLTS") + "R1 10k +5V VOLTS\nR2 10k VOLTS GND",
    ),
    "esp32-flash-pins": (
        "error",
        "U2 pin 7 (SD2): the memory inside the module uses this pin.",
        esp32(sd2="LED") + "LED1 red LED $led\nR1 1k $led GND",
        esp32(),
    ),
    "stm32-vcap": (
        "error",
        "U2 pin 3 (VCAP_1) has no capacitor to ground.",
        stm32("STM32F405RGTx", "VCAP_1="),
        stm32("STM32F405RGTx", "VCAP_1=$vcap") + "C3 2.2uF $vcap GND",
    ),
    "stm32-boot0": (
        "warning",
        "U2 pin 3 (BOOT0) floats",
        stm32("STM32F405RGTx", "BOOT0="),
        stm32("STM32F405RGTx", "BOOT0=$boot") + "R1 10k $boot GND",
    ),
    "stm32f103-usb": (
        "error",
        "D+ from U2 pin 3 (PA12) to J2 has no 1.5 kΩ pull-up.",
        stm32("STM32F103C8Tx", "PA12=D+ PA11=D-") + "J2 USB_B_Micro VBUS=+5V D+=D+ D-=D- GND=GND",
        stm32("STM32F103C8Tx", "PA12=D+ PA11=D-") + "J2 USB_B_Micro VBUS=+5V D+=D+ D-=D- GND=GND\n"
        "R1 1.5k +3V3 D+",
    ),
    "rp2040-pins": (
        "warning",
        "U2 pin 3 (TESTEN) is not on ground.",
        rp2040(testen=""),
        rp2040(),
    ),
    "stm32-pins": (
        "error",
        "SDA goes to U2 pin 3 (PB6) and SCL goes to U2 pin 4 (PB7), but PB6 is I2C1_SCL and PB7 is"
        " I2C1_SDA.",
        stm32("STM32F405RGTx", F405_I2C.format("SDA", "SCL")) + "J2 Conn_01x02 1=SDA 2=SCL",
        stm32("STM32F405RGTx", F405_I2C.format("SCL", "SDA")) + "J2 Conn_01x02 1=SDA 2=SCL",
    ),
    "unusual-pin": (
        "info",
        "U2 (TP4056): pin 3 (PROG) has no resistor to ground. 18 of 19 other authors put one",
        CHARGER.format("R3 1.2k +5V $prog"),
        CHARGER.format("R3 1.2k $prog GND"),
    ),
}


def lint(text: str) -> list[Finding]:
    made = circuit(text)
    return [finding for rule in RULES.values() for finding in rule.run(made)]


def test_every_rule_has_a_case() -> None:
    assert list(CASES) == list(RULES)


@pytest.mark.parametrize("rule", CASES)
def test_finds_the_mistake(rule: str) -> None:
    severity, text, wrong, _ = CASES[rule]
    findings = [finding for finding in lint(wrong) if finding.rule == rule]
    assert len(findings) == 1
    assert findings[0].severity == severity
    assert text in findings[0].message


@pytest.mark.parametrize("rule", CASES)
def test_is_quiet_about_the_right_circuit(rule: str) -> None:
    assert [(f.rule, f.message) for f in lint(CASES[rule][3])] == []


USB_C = "J2 USB_C_Receptacle VBUS=+5V GND=GND CC1={} CC2={}\nC1 10uF +5V GND\n"
TWO_SENSORS = (
    SUPPLY + "R1 4.7k +3V3 SDA\nR2 4.7k +3V3 SCL\n"
    f"U3 VL53L0X {SENSOR} SDA=SDA SCL=SCL {{}}\nU4 VL53L0X {SENSOR} SDA=SDA SCL=SCL {{}}\n"
)
ESP32_S3 = (
    SUPPLY
    + (
        "U2 RF_Module:ESP32-S3-WROOM-1-{} VDD=+3V3 GND=GND EN=EN IO0= IO45={} IO46= IO35={} IO36="
        " IO37= IO38= IO39= IO40= IO41=\n"
    )
    + ESP32_ENABLE
)

# rule: what is special, expected severity (None: no finding), text in the message, circuit
SPECIAL: list[tuple[str, str, str | None, str, str]] = [
    ("no-supply", "a sheet of a larger design", None, "", "U2 SHT31 VDD=VDD_SENSOR GND=GND"),
    (
        "no-supply",
        "fed through a ferrite",
        None,
        "",
        SUPPLY + "FB1 600R +3V3 +3V3A\nU2 ADS1115 VDD=+3V3A GND=GND\nC3 100nF +3V3A GND",
    ),
    (
        "swapped-supply",
        "supply pin on ground",
        "error",
        "U2 pin 1 (VDD) is a supply pin, but it is on GND.",
        SUPPLY + "U2 SHT31 VDD=GND VSS=GND",
    ),
    (
        "swapped-supply",
        "both the wrong way round",
        "error",
        "U2 is connected the wrong way round: pin 2 (VSS) is on +3V3, and pin 1 (VDD) on GND.",
        SUPPLY + "U2 SHT31 VDD=GND VSS=+3V3",
    ),
    (
        "swapped-supply",
        "motor driver with a logic supply called VSS",
        None,
        "",
        SUPPLY + "U2 L298N VS=+5V VSS=+3V3 GND=GND\nC3 100nF +3V3 GND",
    ),
    (
        "swapped-supply",
        "return of a supply",
        None,
        "",
        "J1 Conn_01x02 1=PWR_IN+ 2=PWR_IN-\nC1 1uF PWR_IN+ PWR_IN-\n"
        "U1 INA180 VS=PWR_IN+ GND=PWR_IN- OUT=A",
    ),
    (
        "no-supply",
        "chip that makes its own 3.3 V",
        None,
        "",
        SUPPLY + "U2 CH334P V5=+5V VDD33=$own GND=GND\nC3 1uF $own GND",
    ),
    (
        "regulator-voltage",
        "voltage that only the symbol tells",
        "warning",
        "U1 (AMS1117-3.3) gives 3.3 V, but feeds +5V.",
        "J1 Conn_01x02 1=+12V 2=GND\nC1 10uF +12V GND\nC2 22uF +5V GND\n"
        "U1 Regulator_Linear:AMS1117-3.3!LDO GND=GND VO=+5V VI=+12V",
    ),
    (
        "regulator-voltage",
        "within the tolerance of a rail name",
        "warning",
        "gives 3 V, but feeds +3V3",
        SUPPLY.replace("AMS1117-3.3", "XC6206P302MR"),
    ),
    (
        "regulator-capacitors",
        "no input capacitor",
        "warning",
        "No capacitor at the input of U1",
        SUPPLY.replace("C1 10uF +5V GND", ""),
    ),
    (
        "regulator-capacitors",
        "capacitor behind a ferrite",
        None,
        "",
        SUPPLY.replace("C1 10uF +5V GND", "FB1 600R +5V VUSB\nC1 10uF VUSB GND"),
    ),
    (
        "regulator-capacitors",
        "capacitor behind a resistor of a few ohms",
        None,
        "",
        SUPPLY.replace("C1 10uF +5V GND", "R1 1R +5V $in\nC1 10uF $in GND"),
    ),
    (
        "regulator-capacitors",
        "regulator that needs none",
        None,
        "",
        "J1 Conn_01x02 1=+5V 2=GND\nU1 TLV73333PDBV IN=+5V GND=GND OUT=+3V3\nR1 1k +3V3 GND",
    ),
    (
        "missing-decoupling",
        "unused bank of an FPGA",
        None,
        "",
        MCU.format("VCCO_1:power_in=$bank IO1=$bank"),
    ),
    (
        "missing-decoupling",
        "radio amplifier fed through a coil",
        None,
        "",
        SUPPLY + "L1 15nH +3V3 $rf\nU2 PGA-103 VDD=$rf GND=GND IN=A\nC3 100pF $rf B",
    ),
    (
        "missing-decoupling",
        "addressable LEDs",
        "info",
        "No capacitor from VLED",
        SUPPLY + "R1 1 +5V VLED\nD1 WS2812B VDD=VLED GND=GND DIN=A DOUT=",
    ),
    (
        "missing-decoupling",
        "a board with its own capacitors",
        None,
        "",
        "A1 Arduino_Nano 5V=+5V GND=GND D2=SDA\nU1 SHT31 VDD=+5V GND=GND",
    ),
    (
        "split-ground",
        "isolated part",
        None,
        "",
        SUPPLY + "J2 Conn_01x02 1=VISO 2=GNDISO\nC3 1uF VISO GNDISO\n"
        "U2 ISO1540 VCC1=+3V3 GND1=GND VCC2=VISO GND2=GNDISO",
    ),
    (
        "split-ground",
        "joined by a net tie that nobody fits",
        None,
        "",
        MCU.format("VSSA=AGND") + "R1 1k AGND A\nNT1 tie AGND GND",
    ),
    (
        "split-ground",
        "ground of a PLL that stays open",
        None,
        "",
        MCU.format("GNDPLL=GNDPLL") + "C3 100nF $pll GNDPLL",
    ),
    (
        "wrong-rail",
        "pin number behind the voltage",
        None,
        "",
        SUPPLY + "J2 Conn_PC104 5V98=+5V GND99=GND",
    ),
    (
        "i2c-pull-up",
        "only one line",
        "info",
        "SCL between U2 and U3 has no pull-up on this board.",
        MCU.format("PB6=SCL PB7=SDA") + f"U3 SHT31 {SENSOR} SDA=SDA SCL=SCL\nR1 4.7k +3V3 SDA",
    ),
    (
        "i2c-pull-up",
        "the bus leaves the board",
        "info",
        "on this board",
        MCU.format("PB6=SCL PB7=SDA")
        + f"U3 SHT31 {SENSOR} SDA=SDA SCL=SCL\nJ2 Conn_01x02 1=SDA 2=SCL",
    ),
    (
        "i2c-pull-up",
        "pull-up behind a series resistor and a jumper",
        None,
        "",
        MCU.format("PB6=$a PB7=$b") + f"U3 SHT31 {SENSOR} SDA=SDA SCL=SCL\nR1 100 $a SCL\n"
        "R2 100 $b SDA\nR3 4.7k SCL $j\nR4 4.7k SDA $j\nJP1 open $j +3V3",
    ),
    (
        "i2c-pull-up",
        "a chip that uses the pins for SPI",
        None,
        "",
        MCU.format("PB6=SCL PB7=SDA PB8=CS") + f"U3 BMP280 {SENSOR} SDA=SDA SCL=SCL CSB=CS",
    ),
    (
        "i2c-pull-up",
        "pull-ups that the controller switches",
        None,
        "",
        MCU.format("PB6=SCL PB7=SDA PB8=PULL")
        + f"U3 SHT31 {SENSOR} SDA=SDA SCL=SCL\nR1 4.7k SDA PULL\nR2 4.7k SCL PULL",
    ),
    (
        "i2c-pull-up",
        "port with pull-ups inside the sensor",
        None,
        "",
        MCU.format("") + f"U3 STCC4 {SENSOR} SDA_C=$d SCL_C=$c\nU4 SHT41 {SENSOR} SDA=$d SCL=$c",
    ),
    (
        "swapped-lines",
        "data lines of a USB port",
        "error",
        "D+ and D- are swapped between J2 and U2.",
        SUPPLY + f"U2 CP2102N {SENSOR} D+=DP D-=DM\nJ2 USB_B_Micro VBUS=+5V D+=DM D-=DP GND=GND",
    ),
    (
        "swapped-lines",
        "charging port with joined data lines",
        None,
        "",
        SUPPLY + f"U2 BQ24157 {SENSOR} D+=DP D-=DM\nJ2 USB_A VBUS=+5V D+=J D-=J GND=GND",
    ),
    (
        "swapped-label",
        "both lines give one finding",
        "error",
        "SCL goes to U3 pin 3 (SDA) and SDA goes to U3 pin 4 (SCL).",
        MCU.format("PB6=SCL PB7=SDA")
        + f"U3 SHT31 {SENSOR} SDA=SCL SCL=SDA\nR1 4.7k +3V3 SDA\nR2 4.7k +3V3 SCL",
    ),
    (
        "swapped-label",
        "data lines of an SPI chip",
        "error",
        "FLASH_MOSI goes to U3 pin 3 (DO(IO1)) and FLASH_MISO goes to U3 pin 4 (DI(IO0)).",
        MCU.format("PB14=FLASH_MISO PB15=FLASH_MOSI")
        + f"U3 W25Q128JVS {SENSOR} DO(IO1)=FLASH_MOSI DI(IO0)=FLASH_MISO CLK=SCK ~{{CS}}=CS",
    ),
    (
        "swapped-label",
        "name behind a resistor",
        "error",
        "SPI1_MISO goes to U3 pin 3 (SDI), which is the data input.",
        MCU.format("PA6=SPI1_MISO") + "R1 22 SPI1_MISO $1\n"
        f"U3 MCP3911 {SENSOR} SDI=$1 SDO= SCK=SCK ~{{CS}}=CS",
    ),
    (
        "swapped-label",
        "SPI chip with the right names",
        None,
        "",
        MCU.format("PA6=SPI1_MISO PA7=SPI1_MOSI")
        + f"U3 MCP3911 {SENSOR} SDI=SPI1_MOSI SDO=SPI1_MISO SCK=SCK ~{{CS}}=CS",
    ),
    (
        "swapped-label",
        "chip that leads the SPI bus",
        None,
        "",
        f"U3 CH341A {SENSOR} DOUT=MOSI DIN=MISO SCK=SCK CS0=CS\n"
        f"U4 W25Q128JVS {SENSOR} DO=MISO DI=MOSI CLK=SCK ~{{CS}}=CS",
    ),
    (
        "swapped-label",
        "no SPI chip",
        None,
        "",
        MCU.format("PA6=SPI1_MISO") + f"U3 74LVC1T45 {SENSOR} DO=MOSI_5V DI=SPI1_MISO",
    ),
    (
        "swapped-uart",
        "bus driver names its pins after the controller",
        None,
        "",
        MCU.format("USART1_TX:output=TX USART1_RX:input=RX")
        + f"U3 SN65HVD230 {SENSOR} TXD:output=TX RXD:input=RX CANH=H CANL=L",
    ),
    (
        "i2c-address",
        "no address pins",
        "warning",
        "U3 and U4 (VL53L0X) are on the same I²C bus and have no address pins.",
        TWO_SENSORS.format("", ""),
    ),
    (
        "i2c-address",
        "the controller wakes them one by one",
        None,
        "",
        TWO_SENSORS.format("XSHUT=A", "XSHUT=B") + "R3 10k A +3V3\nR4 10k B +3V3",
    ),
    (
        "i2c-address",
        "address set with resistors",
        None,
        "",
        TWO_SENSORS.format("ADDR=A", "ADDR=B") + "R3 10k A +3V3\nR4 10k B GND",
    ),
    (
        "led-resistor",
        "driven by a chip",
        "warning",
        "Nothing limits the current through LED1, between STATUS and GND.",
        MCU.format("PA5=STATUS") + "LED1 red STATUS GND",
    ),
    (
        "led-resistor",
        "driven by an LED driver",
        None,
        "",
        SUPPLY + "U2 AL8860 VIN=+5V GND=GND OUT=LED\nLED1 white +5V LED",
    ),
    (
        "reversed-polarity",
        "electrolytic capacitor",
        "error",
        "CP1 is a polarised capacitor with + on GND and - on +5V.",
        SUPPLY + "CP1 100uF GND +5V",
    ),
    (
        "reversed-polarity",
        "LED",
        "error",
        "LED1 never lights",
        SUPPLY + "LED1 red GND $led\nR1 1k $led +3V3",
    ),
    (
        "reversed-polarity",
        "capacitor on a negative rail",
        None,
        "",
        "J1 Conn_01x03 1=-12V 2=GND 3=+12V\nCP1 100uF GND -12V\nCP2 100uF +12V GND",
    ),
    (
        "reversed-polarity",
        "TVS diode for both directions",
        None,
        "",
        SUPPLY + "D1 Diode:SMAJ12CA +5V GND",
    ),
    (
        "reversed-polarity",
        "TVS diode of an unknown type",
        "warning",
        "D1 conducts from +5V straight to GND.",
        SUPPLY + "D1 Device:D_TVS +5V GND",
    ),
    (
        "reversed-polarity",
        "diode of a step-down converter",
        "error",
        "D1 conducts from U1 pin 3 (SW) straight to GND.",
        buck("MP1584", "BST=$b COMP=$c") + "D1 SS34 $sw GND",
    ),
    (
        "reversed-polarity",
        "diode of a step-down converter the right way round",
        None,
        "",
        buck("MP1584", "BST=$b COMP=$c") + "D1 SS34 GND $sw",
    ),
    (
        "reversed-polarity",
        "diode of a step-up converter",
        "error",
        "D1 lets nothing through to +12V: its cathode is on U1 pin 4 (SW), the switch pin of the"
        " converter.",
        STEP_UP + "D1 SS34 +12V $sw",
    ),
    (
        "reversed-polarity",
        "diode of a step-up converter the right way round",
        None,
        "",
        STEP_UP + "D1 SS34 $sw +12V",
    ),
    (
        "reversed-polarity",
        "ceramic capacitor with the wrong symbol",
        None,
        "",
        SUPPLY + "C3 Device:C_Polarized!10uF@Capacitor_SMD:C_0805_2012Metric GND +5V",
    ),
    (
        "reversed-polarity",
        "lamp for a reversed input",
        "warning",
        "That is fine if it warns of a reversed input.",
        SUPPLY + "J2 Conn_01x02 1=VIN 2=GND\nC3 1uF VIN GND\nLED1 red GND $led\nR1 1k $led VIN",
    ),
    (
        "reversed-polarity",
        "LEDs between a controller and ground, turned round",
        "error",
        "LED1 and LED2 never light: their anodes are on ground, and U2 pin 3 (PA0) and pin 4 (PA1)"
        " are never below that.",
        MCU.format("PA0=A PA1=B") + "R1 330 A $a\nLED1 red GND $a\nR2 330 B $b\nLED2 red GND $b",
    ),
    (
        "reversed-polarity",
        "LED between the supply and a controller, turned round",
        "error",
        "LED1 never lights: its cathode is on +3V3, and U2 pin 3 (PA0) is never above that.",
        MCU.format("PA0=A") + "R1 330 A $a\nLED1 red $a +3V3\nJ2 Conn_01x02 1=A 2=GND",
    ),
    (
        "reversed-polarity",
        "LED at a transistor to ground, turned round",
        "error",
        "LED1 never lights: its cathode is on +5V, and Q1 pin 3 (C) is never above that.",
        LAMP.replace("$load", "$led") + "LED1 red $c $led\nQ1 MMBT3904 B=$b E=GND C=$c",
    ),
    (
        "reversed-polarity",
        "LED at a controller board, turned round",
        "error",
        "LED1 never lights: its cathode is on +3V3, and A1 pin 4 (IO8) is never above that.",
        SUPPLY + "A1 RF_Module:ESP32-C3-SuperMini 5V=+5V GND=GND 3V3=+3V3 IO8:bidirectional=A\n"
        "R1 330 A $a\nLED1 red $a +3V3",
    ),
    (
        "reversed-polarity",
        "LED on 3.3 V at an output of 5 V",
        None,
        "",
        SUPPLY + "U2 74AHCT1G125 VCC=+5V GND=GND A=IN OE=GND Y:output=OUT\nC3 100nF +5V GND\n"
        "R1 330 OUT $a\nLED1 red $a +3V3\nJ2 Conn_01x02 1=IN 2=GND",
    ),
    (
        "reversed-polarity",
        "LED at an output below ground",
        None,
        "",
        SUPPLY + "U2 Regulator_SwitchedCapacitor:ICL7660 V+=+5V GND=GND -VOUT:output=$n\n"
        "C3 10uF +5V GND\nC4 10uF GND $n\nR1 1k $n $k\nLED1 red GND $k",
    ),
    (
        "reversed-polarity",
        "LED at an op-amp with a negative supply",
        None,
        "",
        "J1 Conn_01x04 1=+12V 2=GND 3=-12V 4=IN\n"
        "U1 Amplifier_Operational:TL071 +=IN -=OUT ~:output=OUT V+=+12V V-=-12V\n"
        "C1 100nF +12V GND\nC2 100nF -12V GND\nR1 1k OUT $k\nLED1 red GND $k",
    ),
    (
        "reversed-polarity",
        "LED on two rails that are drawn as one",
        None,
        "",
        MCU.format("PA0=A") + "R1 330 A $k\nLED1 red +5V|GND $k",
    ),
    (
        "reversed-polarity",
        "LED on 3.3 V behind a pull-up to 5 V",
        None,
        "",
        LAMP.replace("$load", "$c") + "R1 1k $c $a\nLED1 red $a +3V3\nQ1 MMBT3904 B=$b E=GND C=$c",
    ),
    (
        "reversed-polarity",
        "LED at a transistor and at a connector",
        None,
        "",
        LAMP.replace("$load", "+5V_OUT")
        + "LED1 red $c +3V3\nQ1 MMBT3904 B=$b E=GND C=$c\nJ2 Conn_01x02 1=$c 2=+5V_OUT",
    ),
    (
        "reversed-polarity",
        "LED at a transistor to a higher rail",
        None,
        "",
        LAMP.replace("$load", "+5V_OUT")
        + "LED1 red $c +3V3\nQ1 MMBT3906 B=$b E=+5V C=$c\nJ2 Conn_01x02 1=+5V_OUT 2=GND",
    ),
    (
        "reversed-polarity",
        "LED that shows a blown fuse",
        None,
        "",
        SUPPLY + "Q1 AO3401A@SOT-23 G=GND S=+5V D=$q\nF1 1A $q +5V_OUT\nR1 1k $q $a\n"
        "LED1 red $a +5V_OUT\nJ2 Conn_01x02 1=+5V_OUT 2=GND",
    ),
    ("shorted-part", "a bridge of 0 ohm", None, "", SUPPLY + "R1 0R GND GND"),
    (
        "shorted-part",
        "ferrite bead between two grounds with one name",
        "warning",
        "FB1 has both pins on GND, so it does nothing.",
        SUPPLY + "FB1 600R GND GND",
    ),
    (
        "crystal-pins",
        "symbol with ground at 2 and 3",
        "error",
        "XO goes to pad 4 of Y1. That is the case: the quartz is between pads 1 and 3.",
        CRYSTAL.format("XI", "GND", "GND", "XO"),
    ),
    (
        "crystal-pins",
        "package that may be different",
        None,
        "",
        CRYSTAL.format("GND", "XI", "GND", "XO").replace("3225-4Pin_3.2x2.5mm", "HC49-4Pin"),
    ),
    (
        "crystal-pins",
        "case not on ground",
        None,
        "",
        CRYSTAL.format("XI", "$case", "XO", "$case"),
    ),
    (
        "crystal-pins",
        "oscillator with one end of the quartz on ground",
        None,
        "",
        CRYSTAL.format("XI", "", "GND", ""),
    ),
    (
        "reversed-polarity",
        "one-way protection diode at an input, symbol without names for the ends",
        "error",
        "D1 conducts from INPUT straight to GND.",
        SUPPLY + "D1 Diode:SMAJ10A@Diode_SMD:D_SMA A1=GND A2=INPUT\nJ2 Conn_01x02 1=INPUT 2=GND",
    ),
    (
        "reversed-polarity",
        "one-way protection diode the right way round",
        None,
        "",
        SUPPLY + "D1 Diode:SMAJ10A@Diode_SMD:D_SMA A1=INPUT A2=GND\nJ2 Conn_01x02 1=INPUT 2=GND",
    ),
    (
        "reversed-polarity",
        "protection diode for both directions",
        None,
        "",
        SUPPLY + "D1 Diode:SMAJ10CA@Diode_SMD:D_SMA A1=GND A2=INPUT\nJ2 Conn_01x02 1=INPUT 2=GND",
    ),
    (
        "reversed-polarity",
        "protection diode of an unknown type on a symbol without a direction",
        None,
        "",
        SUPPLY + "D1 Device:D_TVS!TVS@Diode_SMD:D_SMA A1=GND A2=+5V",
    ),
    (
        "reversed-polarity",
        "protection diode with an unknown order of its pins",
        None,
        "",
        SUPPLY + "D1 own:SMAJ10A@own:SMA A1=GND A2=INPUT\nJ2 Conn_01x02 1=INPUT 2=GND",
    ),
    (
        "reversed-polarity",
        "Zener at an input",
        "error",
        "D1 conducts from INPUT straight to GND.",
        SUPPLY + "D1 Device:D_Zener!5V1 INPUT GND\nJ2 Conn_01x02 1=INPUT 2=GND",
    ),
    (
        "reversed-polarity",
        "Zener at an input that can be negative",
        None,
        "",
        SUPPLY + "D1 Device:D_Zener!5V1 INPUT GND\nJ2 Conn_01x03 1=INPUT 2=GND 3=-12V",
    ),
    (
        "reversed-polarity",
        "two Zeners in series, for both directions",
        None,
        "",
        SUPPLY + "D1 Device:D_Zener!5V1 $x GND\nD2 Device:D_Zener!5V1 $x INPUT\n"
        "J2 Conn_01x02 1=INPUT 2=GND",
    ),
    (
        "reversed-polarity",
        "ordinary diode that keeps an input from going negative",
        None,
        "",
        SUPPLY + "D1 1N4148 INPUT GND\nJ2 Conn_01x02 1=INPUT 2=GND",
    ),
    (
        "swapped-lines",
        "two rows of a USB-C socket joined the wrong way",
        "error",
        "A6 of J2 is joined with B7, and A7 with B6. The port works only with the plug one way",
        SUPPLY + USB_ROWS.format("DP", "DM", "DM", "DP"),
    ),
    (
        "swapped-lines",
        "USB pins of a microcontroller that have two names",
        "error",
        "D+ and D- are swapped between J2 and U2.",
        SUPPLY + "U2 ESP32-C3 VDD=+3V3 GND=GND GPIO18/USB_D-=$a GPIO19/USB_D+=$b\n"
        "J2 USB_B_Micro VBUS=+5V D-=B D+=A GND=GND\nR1 22 $a A\nR2 22 $b B",
    ),
    (
        "swapped-lines",
        "USB pins of a microcontroller, function first",
        "error",
        "D+ and D- are swapped between J2 and U2.",
        SUPPLY + "U2 STM32G0B1KEUx VDD=+3V3 GND=GND USB_DM(PA11)=$a USB_DP(PA12)=$b\n"
        "J2 USB_B_Micro VBUS=+5V D-=$b D+=$a GND=GND",
    ),
    (
        "swapped-lines",
        "USB pins of a microcontroller, right way round",
        None,
        "",
        SUPPLY + "U2 ESP32-C3 VDD=+3V3 GND=GND GPIO18/USB_D-=$a GPIO19/USB_D+=$b\n"
        "J2 USB_B_Micro VBUS=+5V D-=$a D+=$b GND=GND",
    ),
    (
        "swapped-lines",
        "two rows of a USB-C socket",
        None,
        "",
        SUPPLY + USB_ROWS.format("DP", "DM", "DP", "DM"),
    ),
    (
        "swapped-lines",
        "charging port with D+ and D- joined",
        None,
        "",
        SUPPLY + USB_ROWS.format("D", "D", "D", "D"),
    ),
    *(
        ("stm32-pins", what, severity, text, stm32(name, pins) + more)
        for what, severity, text, name, pins, more in (
            (
                "function that this type does not have",
                "error",
                "I2C1_SCL goes to U2 pin 3 (PB6), but this pin has no I²C function.",
                "STM32G431CBTx",
                G431_I2C.format("I2C1_SCL", "I2C1_SDA"),
                "J2 Conn_01x02 1=I2C1_SCL 2=I2C1_SDA",
            ),
            (
                "only one line of the bus is wrong",
                "error",
                "SCL goes to U2 pin 3 (PB6), but this pin has no I²C function.",
                "STM32G431CBTx",
                G431_I2C.format("SCL", "SDA"),
                "J2 Conn_01x02 1=SCL 2=SDA",
            ),
            (
                "whole bus at other pins, but its name asks for the function",
                "error",
                "I2C1_SCL goes to U2 pin 7 (PA0) and I2C1_SDA goes to U2 pin 8 (PA1), but these"
                " pins have no I²C function.",
                "STM32G431CBTx",
                G431_I2C.format("", "") + " PA0[TIM2_CH1]=I2C1_SCL PA1[TIM2_CH2]=I2C1_SDA",
                "J2 Conn_01x02 1=I2C1_SCL 2=I2C1_SDA",
            ),
            (
                "whole bus at other pins",
                "info",
                "IMU_SDA goes to U2 pin 6 (PB4) and IMU_SCL goes to U2 pin 7 (PB5), but these pins"
                " have no I²C function. That works only in software.",
                "STM32F405RGTx",
                F405_I2C.format("", "") + " PB4[SPI1_MISO]=IMU_SDA PB5[SPI1_MOSI]=IMU_SCL",
                "J2 Conn_01x02 1=IMU_SCL 2=IMU_SDA",
            ),
            (
                "display with SPI lines called SCL and SDA",
                None,
                "",
                "STM32F405RGTx",
                F405_I2C.format("", "") + " PA5[SPI1_SCK]=LCD_SCL PA7[SPI1_MOSI]=LCD_SDA",
                "J2 Conn_01x02 1=LCD_SCL 2=LCD_SDA",
            ),
            (
                "memory chip without net names",
                "error",
                "U3 pin 3 (DI) goes to U2 pin 3 (PA6) and U3 pin 2 (DO) goes to U2 pin 4 (PA7),"
                " but PA6 is SPI1_MISO and PA7 is SPI1_MOSI.",
                "STM32F405RGTx",
                "PA6[SPI1_MISO]=$di PA7[SPI1_MOSI]=$do PA5[SPI1_SCK]=$clk",
                "U3 W25Q64 CS=+3V3 DO=$do DI=$di CLK=$clk VCC=+3V3 GND=GND",
            ),
            (
                "data lines of a type that can swap them back",
                "info",
                "MOSI goes to U2 pin 3 (PA6) and MISO goes to U2 pin 4 (PA7), but PA6 is SPI1_MISO"
                " and PA7 is SPI1_MOSI. The software has to swap them back.",
                "STM32H743VITx",
                "PA6[SPI1_MISO]=MOSI PA7[SPI1_MOSI]=MISO PA5[SPI1_SCK]=SCK",
                "J2 Conn_01x03 1=MISO 2=MOSI 3=SCK",
            ),
            (
                "clock at a data pin of such a type",
                "error",
                "SCK goes to U2 pin 3 (PA6) and MISO goes to U2 pin 5 (PA5), but PA6 is SPI1_MISO"
                " and PA5 is SPI1_SCK.",
                "STM32H743VITx",
                "PA6[SPI1_MISO]=SCK PA7[SPI1_MOSI]=MOSI PA5[SPI1_SCK]=MISO",
                "J2 Conn_01x03 1=MISO 2=MOSI 3=SCK",
            ),
            (
                "sensor without net names",
                "error",
                "U3 pin 1 (SDA) goes to U2 pin 3 (PB6) and U3 pin 2 (SCL) goes to U2 pin 4 (PB7),"
                " but PB6 is I2C1_SCL and PB7 is I2C1_SDA.",
                "STM32F405RGTx",
                F405_I2C.format("$d", "$c"),
                "U3 SHT31 SDA=$d SCL=$c VDD=+3V3 VSS=GND",
            ),
            (
                "name that is wrong only at the memory chip",
                None,
                "",
                "STM32F405RGTx",
                "PA6[SPI1_MISO]= PA7[SPI1_MOSI]=MISO PA5[SPI1_SCK]=$clk",
                "U3 W25Q64 CS=+3V3 DO= DI=MISO CLK=$clk VCC=+3V3 GND=GND",
            ),
            (
                "programmer chip that leads the bus",
                None,
                "",
                "STM32F405RGTx",
                "PA6[SPI1_MISO]=$a PA7[SPI1_MOSI]=$b PA5[SPI1_SCK]=$clk",
                "U3 CH341A SCS= SCK=$clk SDI=$a SDO=$b VCC=+3V3 GND=GND",
            ),
            (
                "audio chip without chip select",
                None,
                "",
                "STM32F405RGTx",
                "PE3[SAI1_SD_B]=$a PA5[SPI1_SCK]= PA6[SPI1_MISO]=",
                "U3 WM8731 DOUT=$a SCLK= VDD=+3V3 VSS=GND",
            ),
            (
                "sensor for both buses",
                None,
                "",
                "STM32F405RGTx",
                F405_I2C.format("$c", "$d"),
                "U3 BMP390 SCK=$c SDI=$d SDO=GND CSB=+3V3 VDD=+3V3 VSS=GND",
            ),
            (
                "CAN transceiver",
                "error",
                "U3 pin 1 (TXD) goes to U2 pin 3 (PA11) and U3 pin 2 (RXD) goes to U2 pin 4 (PA12),"
                " but PA11 is CAN1_RX and PA12 is CAN1_TX.",
                "STM32F405RGTx",
                "PA11[CAN1_RX,USB_OTG_FS_DM]=$t PA12[CAN1_TX,USB_OTG_FS_DP]=$r",
                "U3 SN65HVD230 TXD=$t RXD=$r CANH=H CANL=L VCC=+3V3 GND=GND",
            ),
            (
                "CAN at pins without CAN",
                "error",
                "CAN_RX goes to U2 pin 5 (PA8) and CAN_TX goes to U2 pin 6 (PA9), but these pins"
                " have no CAN function.",
                "STM32F405RGTx",
                "PA11[CAN1_RX]= PA12[CAN1_TX]= PA8[TIM1_CH1]=CAN_RX PA9[TIM1_CH2]=CAN_TX",
                "J2 Conn_01x02 1=CAN_RX 2=CAN_TX",
            ),
            (
                "USB bridge at the serial port",
                None,
                "",
                "STM32F405RGTx",
                "PA9[USART1_TX]=$t PA10[USART1_RX]=$r PA11[CAN1_RX]= PA12[CAN1_TX]=",
                "U3 CP2102 RXD=$t TXD=$r VDD=+3V3 GND=GND",
            ),
            (
                "lamp for the CAN bus",
                None,
                "",
                "STM32F405RGTx",
                "PA11[CAN1_RX]= PA12[CAN1_TX]= PB2[RTC_OUT]=LED_CAN_TX",
                "R1 1k LED_CAN_TX $led\nLED1 green $led GND",
            ),
            (
                "USB at pins without USB",
                "error",
                "J2 pin 2 (D+) goes to U2 pin 3 (PA10) and J2 pin 3 (D-) goes to U2 pin 4 (PA9),"
                " but these pins have no USB function.",
                "STM32F303RETx",
                "PA10[USART1_RX]=$p PA9[USART1_TX]=$n PA11[USB_DM]= PA12[USB_DP]=",
                "J2 USB_B_Micro VBUS=+5V D+=$p D-=$n GND=GND",
            ),
            (
                "debug port",
                "error",
                "SWCLK goes to U2 pin 3 (PA13) and SWDIO goes to U2 pin 4 (PA14), but PA13 is"
                " JTMS-SWDIO and PA14 is JTCK-SWCLK.",
                "STM32F405RGTx",
                "PA13[SYS_JTMS-SWDIO]=SWCLK PA14[SYS_JTCK-SWCLK]=SWDIO",
                "J2 Conn_01x02 1=SWCLK 2=SWDIO",
            ),
            (
                "programmer for another chip",
                None,
                "",
                "STM32F405RGTx",
                "PA13[SYS_JTMS-SWDIO]= PA14[SYS_JTCK-SWCLK]= PB1[TIM3_CH4]=SWCLK"
                " PB2[RTC_OUT]=SWDIO",
                "J2 Conn_01x02 1=SWCLK 2=SWDIO",
            ),
            (
                "serial port with the number of the chip",
                "error",
                "USART6_RX goes to U2 pin 3 (PC6), but this pin is USART6_TX.",
                "STM32F405RGTx",
                "PC6[USART6_TX]=USART6_RX PC7[USART6_RX]=",
                "J2 Conn_01x02 1=USART6_RX 2=GND",
            ),
            (
                "type that can swap its serial pins",
                None,
                "",
                "STM32G474RETx",
                "PC6[USART6_TX]=USART6_RX PC7[USART6_RX]=",
                "J2 Conn_01x02 1=USART6_RX 2=GND",
            ),
            (
                "serial port with the number of something else",
                None,
                "",
                "STM32F405RGTx",
                "PC6[USART6_TX]=UART1_RX PC7[USART6_RX]=UART1_TX",
                "J2 Conn_01x02 1=UART1_RX 2=UART1_TX",
            ),
            (
                "two names that disagree",
                "error",
                "U3 pin 2 (DO) goes to U2 pin 3 (PC10), but this pin is SPI3_SCK.",
                "STM32F405RGTx",
                "PC10[I2S3_CK,SPI3_SCK]=SPI3_SCK|SPI3_MISO PC11[SPI3_MISO]=",
                "U3 W25Q64 CS=+3V3 DO=SPI3_SCK|SPI3_MISO DI= CLK= VCC=+3V3 GND=GND",
            ),
            (
                "clock of an audio chip",
                None,
                "",
                "STM32F405RGTx",
                "PE5[SAI1_SCK_A,SPI4_MISO]=I2S_SCK PE2[SPI4_SCK]=",
                "J2 Conn_01x02 1=I2S_SCK 2=GND",
            ),
            (
                "clock of a memory with parallel data",
                None,
                "",
                "STM32H743IGTx",
                "PG8[FMC_SDCLK]=$k PA5[SPI1_SCK]=",
                "U3 W9825G6KH CLK=$k CKE=+3V3 CS=+3V3 DQ0= DQ1= VDD=+3V3 VSS=GND",
            ),
            (
                "another pin of the chip on the same line",
                None,
                "",
                "STM32F405RGTx",
                "PA5[SPI1_SCK]=SCK PC5[ADC1_IN15]=$adc PA6[SPI1_MISO]=MISO",
                "JP1 open $adc SCK",
            ),
            (
                "symbol without functions",
                None,
                "",
                "STM32F405RGTx",
                "PB6=SDA PB7=SCL",
                "J2 Conn_01x02 1=SDA 2=SCL",
            ),
            (
                "bus that this chip does not have",
                None,
                "",
                "STM32F030C8Tx",
                "PA9[I2C1_SCL]= PA10[I2C1_SDA]= PA11[TIM1_CH4]=CAN_RX PA12[TIM1_ETR]=CAN_TX",
                "J2 Conn_01x02 1=CAN_RX 2=CAN_TX",
            ),
        )
    ),
    (
        "base-resistor",
        "transistor with resistors inside",
        None,
        "",
        MCU.format("PA0=BUZZER") + "Q1 DTC143E B=BUZZER E=GND C=$c\nR1 100 +5V $c",
    ),
    (
        "bootstrap-capacitor",
        "capacitor behind a small resistor",
        None,
        "",
        buck("TPS54202", "BOOT=$boot") + "R3 10 $boot $b\nC3 100nF $b $sw",
    ),
    (
        "bootstrap-capacitor",
        "switch output behind a fuse",
        None,
        "",
        BUCK.replace("L1 10uH $sw +5V", "F1 2A $sw $f\nL1 10uH $f +5V").replace(
            "$boot $sw", "$boot $f"
        ),
    ),
    (
        "missing-inductor",
        "coil behind a fuse",
        None,
        "",
        BUCK.replace("L1 10uH $sw +5V", "F1 2A $sw $f\nL1 10uH $f +5V"),
    ),
    (
        "catch-diode",
        "converter with two switches inside",
        None,
        "",
        BUCK.replace("TPS54202", "TPS54302"),
    ),
    (
        "usb-c-cc",
        "one resistor for both pins",
        "error",
        "CC1 and CC2 of J2 share one resistor.",
        USB_C.format("$cc", "$cc") + "R1 5.1k $cc GND",
    ),
    (
        "usb-c-cc",
        "only one resistor",
        "error",
        "J2 pin 4 (CC2) is open, so the plug works one way round only.",
        USB_C.format("$cc", "") + "R1 5.1k $cc GND",
    ),
    (
        "usb-c-cc",
        "resistor to the wrong side",
        "error",
        "goes to a supply instead of ground",
        USB_C.format("$1", "$2") + "R1 5.1k $1 +5V\nR2 5.1k $2 +5V",
    ),
    (
        "usb-c-cc",
        "wrong value",
        "error",
        "J2 pin 3 (CC1) has 10 kΩ to ground instead of 5.1 kΩ.",
        USB_C.format("$1", "$2") + "R1 10k $1 GND\nR2 10k $2 GND",
    ),
    (
        "usb-c-cc",
        "two resistors in parallel",
        None,
        "",
        USB_C.format("$1", "$2") + "R1 10k $1 GND\nR2 10k $1 GND\nR3 10k $2 GND\nR4 10k $2 GND",
    ),
    (
        "usb-c-cc",
        "power delivery chip",
        None,
        "",
        USB_C.format("CC1", "CC2") + "U2 CH224K VDD=+5V GND=GND CC1=CC1 CC2=CC2",
    ),
    (
        "supply-voltage",
        "5 V from a USB connector",
        "error",
        "U2 (W25Q32JV) gets 5 V from USB at VCC, but the absolute maximum is 4.6 V.",
        "J1 USB_B_Micro VBUS=VCC D+= D-= GND=GND\nU2 W25Q32JV VCC=VCC GND=GND\nC1 1uF VCC GND",
    ),
    (
        "supply-voltage",
        "equal parts give one finding",
        "warning",
        "D1, D2 and D3 (WS2812B) get 3.3 V at VDD, but at least 3.5 V is needed.",
        SUPPLY + "".join(f"D{i} LED:WS2812B VDD=+3V3 VSS=GND DIN= DOUT=\n" for i in (1, 2, 3)),
    ),
    (
        "supply-voltage",
        "between a positive and a negative supply",
        "error",
        "U2 (TLV9061) gets 6.6 V in total at V+, but the absolute maximum is 6 V.",
        SUPPLY + "U2 TLV9061 V+=+3V3 V-=-3V3 OUT=A IN=B",
    ),
    (
        "supply-voltage",
        "pin that names the voltage",
        None,
        "",
        SUPPLY + "U2 MCU:ESP32-S3-WROOM-1 5V=+5V GND=GND",
    ),
    (
        "supply-voltage",
        "ready-made board with its own regulator",
        None,
        "",
        SUPPLY + "U2 Modules:Flash_Breakout_W25Q32JV VCC=+5V GND=GND",
    ),
    (
        "supply-voltage",
        "cell of unknown charge is no exact voltage",
        None,
        "",
        "BT1 LiPo +BATT GND\nU1 MCP73831-2-OT VDD=+5V VSS=GND VBAT=+BATT STAT=\n"
        "D1 LED:WS2812B VDD=+BATT VSS=GND DIN= DOUT=",
    ),
    (
        "feedback-divider",
        "a little off",
        "warning",
        "U1 (TPS54202) is set to 4.47 V",
        buck("TPS54202", "BOOT=$boot", above="65k", below="10k") + "C3 100nF $boot $sw",
    ),
    (
        "feedback-divider",
        "two resistors in series",
        None,
        "",
        BUCK.replace("R1 100k +5V $fb", "R1 50k +5V $m\nR5 50k $m $fb"),
    ),
    (
        "feedback-divider",
        "divider at a fixed version",
        "error",
        "U1 (LM2596S-5.0) is the fixed 5 V version set to 15 V by its feedback resistors",
        buck("LM2596S-5.0", above="2k", below="1k") + "D1 SS34 GND $sw",
    ),
    (
        "feedback-divider",
        "reference between output and ADJ",
        "error",
        "U1 (LM317) is set to 5.21 V by its feedback resistors, but the rail is called +3V3.",
        "J1 Conn_01x02 1=+12V 2=GND\nU1 LM317 VI=+12V VO=+3V3 ADJ=$adj\nC1 1uF +12V GND\n"
        "C2 1uF +3V3 GND\nR1 240 +3V3 $adj\nR2 760 $adj GND",
    ),
    (
        "feedback-divider",
        "voltage as a note behind the name",
        None,
        "",
        BUCK.replace("U1 TPS54202", "U1 Regulator_Switching:TPS54202!TPS54202_5V_out"),
    ),
    (
        "regulator-headroom",
        "input below the output",
        "error",
        "U1 (AMS1117-3.3) should make 3.3 V, but its input gets 2.5 V.",
        SUPPLY.replace("+5V", "+2.5V"),
    ),
    (
        "pin-voltage",
        "tied to a higher rail",
        "error",
        "U3 (MCP4725): SCL is tied to +5V (5 V), but the absolute maximum there is 3.6 V.",
        SUPPLY + f"U3 MCP4725 {SENSOR} SCL=+5V",
    ),
    (
        "pin-voltage",
        "divider",
        None,
        "",
        SUPPLY + f"U3 MCP4725 {SENSOR} SCL=$x\nR1 10k +5V $x\nR2 10k $x GND",
    ),
    (
        "pin-voltage",
        "clamped by a Zener diode",
        None,
        "",
        SUPPLY + f"U3 MCP4725 {SENSOR} SCL=$x\nR1 4.7k +5V $x\nD1 BZX84C3V3 GND $x",
    ),
    (
        "logic-level",
        "too low for the next input",
        "info",
        "U3 (SN74HC595) runs from 5 V and needs 3.5 V at SER and SRCLK to read a one, but U2 "
        "gives 3.3 V.",
        MCU.format("PA5=CLK PA7=DATA") + "U3 SN74HC595 VCC=+5V GND=GND SER=DATA SRCLK=CLK",
    ),
    (
        "logic-level",
        "input made for lower levels",
        None,
        "",
        MCU.format("PA5=CLK PA7=DATA") + "U3 SN74HCT595 VCC=+5V GND=GND SER=DATA SRCLK=CLK",
    ),
    (
        "logic-level",
        "open drain output",
        None,
        "",
        esp32(io34="X") + "U3 74LVC1G07 VCC=+5V GND=GND A= Y:output=X\nR1 10k +3V3 X",
    ),
    (
        "crystal-capacitors",
        "clock chip with capacitors inside",
        None,
        "",
        SUPPLY + f"U2 PCF8563 {SENSOR} OSCI=$1 OSCO=$2\nY1 32.768kHz $1 $2",
    ),
    (
        "esp32-strapping",
        "flash voltage of the S3",
        "error",
        "U2 pin 5 (IO45) is held high at reset",
        ESP32_S3.format("N8", "$a", "") + "R1 10k +3V3 $a",
    ),
    (
        "esp32-strapping",
        "S3 module with extra memory",
        None,
        "",
        ESP32_S3.format("N16R8", "$a", "") + "R1 10k +3V3 $a",
    ),
    (
        "esp32-flash-pins",
        "S3 module with eight-line memory",
        "error",
        "U2 pin 7 (IO35): the memory inside the module uses this pin.",
        ESP32_S3.format("N16R8", "", "LED") + "LED1 red LED $led\nR1 1k $led GND",
    ),
    (
        "esp32-flash-pins",
        "S3 module without extra memory",
        None,
        "",
        ESP32_S3.format("N8", "", "LED") + "LED1 red LED $led\nR1 1k $led GND",
    ),
    (
        "esp32-input-only",
        "switch without a pull-up",
        "error",
        "U2 pin 6 (IO34) reads a switch without a pull-up resistor.",
        esp32(io34="BUTTON") + "SW1 button BUTTON GND",
    ),
    (
        "stm32-boot0",
        "always high",
        "error",
        "is always high, so the chip never starts your program",
        stm32("STM32F405RGTx", "BOOT0=$boot") + "R1 10k $boot +3V3",
    ),
    (
        "stm32-boot0",
        "high with a switch",
        None,
        "",
        stm32("STM32F405RGTx", "BOOT0=$boot") + "R1 10k $boot GND\nSW1 boot $boot +3V3",
    ),
    (
        "rp2040-pins",
        "USB without series resistors",
        "info",
        "U2 pin 4 (USB_DP) goes to J3 without 27 Ω.",
        rp2040(plus="USB+", extra="J3 USB_A VBUS=+5V D+=USB+ D-= GND=GND"),
    ),
    (
        "floating-input",
        "TTL inputs read high when open",
        None,
        "",
        "J1 Conn_01x02 1=+5V 2=GND\nU1 74LS14 VCC=+5V GND=GND A= Y:output=\nC1 100nF +5V GND",
    ),
    (
        "floating-input",
        "unused op-amp",
        "info",
        "U1 (LM358): nothing is connected to the inputs 5 (+) and 6 (-). An amplifier with open",
        "J1 Conn_01x02 1=+5V 2=GND\nC1 100nF +5V GND\nR1 1k A GND\nR2 1k B GND\n"
        "U1 Amplifier_Operational:LM358 V+=+5V V-=GND +:input=A -:input=B +:input= -:input=",
    ),
    (
        "unusual-pin",
        "supply pin on ground",
        "warning",
        "U3 (BME280): pin 2 (VDDIO) is on ground. 10 of 10 other authors connect it to a supply.",
        SUPPLY + "U3 BME280 VDD=+3V3 VDDIO=GND GND=GND SDI=A SCK=B SDO=GND CSB=+3V3\n"
        "R1 10k +3V3 A\nR2 10k +3V3 B",
    ),
    (
        "unusual-pin",
        "reset with a pull-up inside, crystal pins used for other things",
        None,
        "",
        stm32("STM32F103C8Tx", "NRST= PD0=A PD1=B BOOT0=GND"),
    ),
    (
        "unusual-pin",
        "one half of an ESD protection",
        None,
        "",
        SUPPLY + "U2 Power_Protection:USBLC6-2SC6 I/O1=D+ GND=GND I/O2=D- I/O2= VBUS= I/O1=",
    ),
    (
        "unusual-pin",
        "part that is not wired yet",
        None,
        "",
        SUPPLY + "U2 TP4056 VCC= GND= PROG= BAT= CE= TEMP= CHRG:output= STDBY:output=",
    ),
    (
        "unusual-pin",
        "ready-made board",
        None,
        "",
        CHARGER.replace("TP4056", "Modules:TP4056_Module").format("R3 1.2k +5V $prog"),
    ),
    (
        "wrong-pinout",
        "generic transistor",
        "warning",
        "Q1 (Q_NMOS_GDS): pins 1, 2, 3 are gate, drain, source in the symbol, but gate, source,",
        LAMP + "Q1 Q_NMOS_GDS@SOT-23 G=PWM D=$load S=GND",
    ),
    (
        "wrong-pinout",
        "TO-92, where every type has its own order",
        "error",
        "Q1 (BC547B): pins 1, 2, 3 are emitter, base, collector in the symbol, but collector,",
        LAMP + "Q1 BC547B@TO-92_Inline E=GND B=$b C=$load",
    ),
    (
        "wrong-pinout",
        "TO-92 with an unknown type",
        None,
        "",
        LAMP + "Q1 XY547@TO-92_Inline E=GND B=$b C=$load",
    ),
    (
        "wrong-pinout",
        "swapped wires that make up for the symbol",
        None,
        "",
        LAMP + "Q1 MMBT2222A@SOT-23 B=$b C=GND E=$load",
    ),
    (
        "wrong-pinout",
        "junction FET",
        None,
        "",
        LAMP + "Q1 MMBFJ201@SOT-23 D=$load S=GND G=$b",
    ),
    (
        "wrong-pinout",
        "LED with the anode on pin 1",
        "error",
        "D1 (RED): pin 1 is the anode in the symbol, but pad 1 of LED_0603 is the cathode.",
        SUPPLY + "R3 1k +3V3 $a\nD1 Eagle:LED!RED@LED_SMD:LED_0603 A=$a K=GND",
    ),
    (
        "wrong-pinout",
        "LED with a footprint of its own",
        None,
        "",
        SUPPLY + "R3 1k +3V3 $a\nD1 Eagle:LED!RED@own:LED_0603 A=$a K=GND",
    ),
    (
        "reversed-transistor",
        "protection against reversed polarity",
        None,
        "",
        "J1 Conn_01x02 1=+5V 2=$minus\nQ1 AO3400A G=+5V S=GND D=$minus\nR1 1k +5V GND",
    ),
    (
        "reversed-transistor",
        "two transistors back to back",
        None,
        "",
        LAMP + "Q1 AO3400A G=PWM S=$s D=GND\nQ2 AO3400A G=PWM S=$s D=$load",
    ),
    (
        "reversed-transistor",
        "negative supply",
        None,
        "",
        LAMP + "J2 Conn_01x02 1=-5V 2=GND\nR5 1k $e -5V\nQ1 MMBT3904 B=$b C=GND E=$e",
    ),
    (
        "reversed-transistor",
        "equal transistors give one finding",
        "error",
        "Q1 and Q2 (AO3400A): the drain is on GND and the source on Net-(load) and FAN.",
        LAMP + "R5 47 +5V FAN\nQ1 AO3400A G=PWM S=$load D=GND\nQ2 AO3400A G=PWM S=FAN D=GND",
    ),
    (
        "gate-drive",
        "threshold above the voltage of the output",
        "warning",
        "Q1 (IRF540N) may stay off. U2 drives the gate, so the gate gets 3.3 V at most, and the "
        "threshold can be 4 V.",
        LAMP + "Q1 IRF540N G=PWM D=$load S=GND",
    ),
    (
        "gate-drive",
        "P-channel MOSFET on a low supply",
        "info",
        "Q1 (AO3407) may not switch on fully. The source is on +3V3, so the gate gets 3.3 V",
        LAMP + "Q1 AO3407 G=PWM S=+3V3 D=$out\nR5 1k $out GND",
    ),
    (
        "gate-drive",
        "gate pulled up to a higher supply",
        None,
        "",
        LAMP + "Q1 IRF540N G=PWM D=$load S=GND\nR5 10k PWM +12V\nJ2 Conn_01x02 1=+12V 2=GND",
    ),
    (
        "no-supply",
        "a chip does not feed itself",
        None,
        "",
        "U1 MCU_ST:STM32G030F6 VDD=+3V3 VBAT:power_in=$bat VSS=GND\nC1 100nF $bat GND\n"
        "U2 SHT31 VDD=+3V3 GND=GND",
    ),
    (
        "no-supply",
        "fed from a reference through 10 kΩ",
        None,
        "",
        SUPPLY + "U3 REF3033 IN=+5V OUT:power_out=$ref GND=GND\nR1 10k $ref $vdd\n"
        "U2 SHT31 VDD=$vdd GND=GND\nC3 100nF $vdd GND",
    ),
    (
        "no-supply",
        "charger that is fed at another pin",
        None,
        "",
        SUPPLY + "U2 MAX77757 CHGIN:power_in=+5V SYS:power_out= VDD:power_in=$own GND=GND\n"
        "C3 1uF $own GND",
    ),
    (
        "no-supply",
        "the most similar rail",
        "error",
        "Nothing feeds +3.3VA, the supply of U2. There is also +3V3A, which has a source.",
        SUPPLY + "FB1 600R +3V3 +3V3A\nU2 ADS1115 VDD=+3.3VA GND=GND\nC3 100nF +3.3VA GND",
    ),
    (
        "no-supply",
        "rail with a second name",
        "error",
        "There is also VDDA_1V8, which has a source.",
        SUPPLY
        + "U3 AMS1117-1.8 GND=GND VI=+5V VO=LDO2_OUT|VDDA_1V8\nC3 22uF LDO2_OUT|VDDA_1V8 GND\n"
        "U2 ADS1115 VDD=+1V8A GND=GND\nC4 100nF +1V8A GND",
    ),
    (
        "no-supply",
        "capacitor in series with the supply pin",
        "error",
        "Only C3 leads to +3V3, and no direct current gets through.",
        SUPPLY + "C3 100nF +3V3 $vdd\nU2 SHT31 VDD=$vdd GND=GND",
    ),
    (
        "swapped-supply",
        "ground pin of an ESD protection",
        "error",
        "D3 pin 2 (GND) is a ground pin, but it is on +5V.",
        SUPPLY + "D3 Power_Protection:USBLC6-2SC6 I/O1=D+ GND=+5V I/O2=D- I/O2=D- VBUS=+5V I/O1=D+",
    ),
    (
        "swapped-supply",
        "single diode between two signals",
        None,
        "",
        SUPPLY + "D1 Power_Protection:TVS1400DRV IN=SENSE+ GND=SENSE-\nR1 1k SENSE+ SENSE-",
    ),
    (
        "swapped-supply",
        "negative regulator that makes a positive voltage",
        None,
        "",
        "J1 Conn_01x02 1=$low 2=VCC\nU1 MC7905 GND=VCC VI=$low VO=GND\n"
        "C1 1uF VCC $low\nC2 1uF VCC GND",
    ),
    (
        "regulator-capacitors",
        "one finding for a net",
        "warning",
        "No capacitor at the input of U1 and U3 (AMS1117-3.3).",
        SUPPLY.replace("C1 10uF +5V GND", "")
        + "U3 AMS1117-3.3 GND=GND VO=+3V3A VI=+5V\nC3 22uF +3V3A GND",
    ),
    (
        "missing-decoupling",
        "two rails of one chip",
        "warning",
        "No capacitor from VDDA and VDDD, supplies of U2, to ground.",
        SUPPLY + "U2 ADS1256 AVDD=VDDA DVDD=VDDD GND=GND\nR1 10 +3V3 VDDA\nR2 10 +3V3 VDDD",
    ),
    (
        "missing-decoupling",
        "simulation",
        None,
        "",
        "V1 Simulation_SPICE:VDC 1=+5V 2=GND\nU1 OPA2134 V+=+5V V-=GND +:input=IN -:input=OUT",
    ),
    (
        "missing-decoupling",
        "real board with symbols for a simulation",
        "warning",
        "No capacitor from VDDA, the supply of U2, to ground.",
        SUPPLY + "U2 ADS1115 VDD=VDDA GND=GND\nR1 pspice:R!10 +3V3 VDDA",
    ),
    (
        "missing-decoupling",
        "feed-through capacitor",
        None,
        "",
        SUPPLY + "C3 Device:C_Feedthrough!1uF 1=+3V3 2=GND 3=VDDA\nU2 ADS1115 VDD=VDDA GND=GND",
    ),
    (
        "split-ground",
        "joined inside a module",
        None,
        "",
        SUPPLY + "U2 ADS1256 DVDD=+3V3 AGND=AGND DGND=GND\nU3 lib:ESP32-DevKitC GND=GND GND=AGND",
    ),
    (
        "split-ground",
        "pin that can be something else",
        None,
        "",
        SUPPLY + "U2 X VDD=+3V3 GND=GND CANL/GND=AGND\nR2 1k SIG AGND",
    ),
    (
        "swapped-lines",
        "symbol that has one name twice",
        None,
        "",
        SUPPLY + "U2 IMXRT USB1_DN= USB1_DP= USB2_DP=USB_N USB2_DP=USB_P VDD=+3V3 VSS=GND\n"
        "U3 HUB USB2_D_N=USB_N USB2_D_P=USB_P VDD=+3V3 VSS=GND",
    ),
    (
        "swapped-uart",
        "transceiver for the K line",
        None,
        "",
        MCU.format("USART1_TX:output=TX") + "U3 L9637 TX:input=TX RX:output= K= VCC=+3V3 GND=GND",
    ),
    (
        "i2c-pull-up",
        "chip with pull-ups of its own",
        None,
        "",
        MCU.format("PB6=SCL PB7=SDA") + f"U3 SHT31 {SENSOR} SDA=SDA SCL=SCL\n"
        "U4 TPD12S016 VCCA=+3V3 GND=GND SDA_A=SDA SCL_A=SCL LS_OE= CT_HPD=",
    ),
    (
        "open-drain",
        "one finding for a chip",
        "warning",
        "U3 pin 3 (Y1) and pin 4 (Y2) can only pull low, and nothing pulls A and B up.",
        SUPPLY + "U3 SN74LVC2G07 VCC=+3V3 GND=GND Y1:open_collector=A Y2:open_collector=B\n"
        "U2 X VDD=+3V3 VSS=GND IN1:input=A IN2:input=B",
    ),
    (
        "floating-input",
        "pins that are no inputs",
        None,
        "",
        SUPPLY + "U2 SN74LVC1G14 NC:input= A:input=IN GND=GND Y:output= VCC=+3V3\n"
        "U3 CD4060BE (PHI)O:input= VDD=+3V3 VSS=GND RST:input=GND\nR1 1k +3V3 IN",
    ),
    (
        "led-resistor",
        "current source",
        None,
        "",
        SUPPLY + "LED1 red +5V $k\nQ1 MMBT3904 B=$b E=$e C=$k\nR3 1k +3V3 $b\nR4 100 $e GND",
    ),
    (
        "reversed-polarity",
        "photodiode",
        None,
        "",
        SUPPLY + "D1 Device:LED!Photodiode $a +3V3\nR1 10k $a GND",
    ),
    (
        "missing-inductor",
        "converter that is not wired yet",
        None,
        "",
        SUPPLY + "U2 TPS54202 GND= SW= VIN= FB= EN= BOOT=",
    ),
    (
        "esp32-enable",
        "pull-up to a rail that is shorted to ground",
        None,
        "",
        (ESP32.format("EN", "", "") + ESP32_ENABLE).replace("+3V3 EN", "GND|+3V3 EN"),
    ),
    (
        "supply-voltage",
        "equal parts with other values",
        "warning",
        "D1 and D2 (WS2812B) get 3.3 V at VDD, but at least 3.5 V is needed.",
        SUPPLY + "D1 LED:WS2812B!STATUS VDD=+3V3 VSS=GND DIN=IN DOUT:output=B\n"
        "D2 LED:WS2812B!COMMS VDD=+3V3 VSS=GND DIN=B DOUT:output=\nR1 330 IN $x",
    ),
    (
        "rp2040-pins",
        "both USB lines",
        "info",
        "U2 pin 4 (USB_DP) and pin 5 (USB_DM) go to J2 without 27 Ω.",
        rp2040(plus="D+").replace("USB_DM=$dm", "USB_DM=D-"),
    ),
    (
        "unusual-pin",
        "open ground pin",
        "warning",
        "U3 (BME280): pin 3 (GND) is open.",
        SUPPLY + "U3 BME280 VDD=+3V3 VDDIO=+3V3 GND= SDI=A SCK=B SDO=GND CSB=+3V3\n"
        "R1 10k +3V3 A\nR2 10k +3V3 B",
    ),
    (
        "wrong-pinout",
        "footprint from Eagle",
        None,
        "",
        LAMP + "Q1 board-eagle-import:PMOSSOT23!FDN340P@board:SOT-23 D=$load S=+5V G=PWM",
    ),
    (
        "wrong-pinout",
        "P-channel MOSFET with drain and source swapped in the symbol",
        None,
        "",
        LAMP + "Q1 BSS84@SOT-23 G=$g D=+5V S=$load\nR5 10k +5V $g\nQ2 AO3400A G=PWM S=GND D=$g",
    ),
    (
        "wrong-pinout",
        "P-channel switch between two rails, drain and source swapped in the symbol",
        None,
        "",
        LAMP + "Q1 BSS84@SOT-23 G=$g D=+5V S=+5V_SW\nR5 10k +5V $g\nQ2 AO3400A G=PWM S=GND D=$g",
    ),
    (
        "reversed-transistor",
        "P-channel switch",
        "error",
        "Q1 (AO3401A): the drain is on +5V and the source on Net-(load).",
        LAMP.replace("R4 47 +5V $load", "R4 47 $load GND")
        + "Q1 AO3401A@SOT-23 G=$g S=$load D=+5V\nR5 10k +5V $g\nQ2 AO3400A@SOT-23 G=PWM S=GND D=$g",
    ),
    (
        "reversed-transistor",
        "P-channel switch behind an optocoupler",
        "error",
        "Q1 (AO3401A): the drain is on +5V and the source on Net-(load).",
        LAMP.replace("R4 47 +5V $load", "R4 47 $load GND")
        + "Q1 AO3401A@SOT-23 G=$g S=$load D=+5V\nR5 10k +5V $g\n"
        "U3 Isolator:PC817 1=$b 2=GND 3=GND 4=$g",
    ),
    (
        "polarity-protection",
        "slow start",
        None,
        "",
        PROTECTED.format("G=$g S=BATT_IN D=VBAT", "R1 100k $g GND\nC5 100nF BATT_IN $g"),
    ),
    (
        "polarity-protection",
        "switch that a controller drives",
        None,
        "",
        PROTECTED.format("G=$g S=BATT_IN D=VBAT", "R1 100k $g GND\nR2 1k $g POWER_ON"),
    ),
    (
        "polarity-protection",
        "behind a fuse, with a resistor and a Zener diode at the gate",
        "error",
        "Q1 (AO3401A) does not protect against reversed polarity: its source is at the input",
        PROTECTED.format("G=$g S=$fused D=VBAT", "F1 1A BATT_IN $fused\nR1 100k $g GND\n")
        + "D1 Device:D_Zener!10V $g $fused",
    ),
    (
        "polarity-protection",
        "chip in front of the transistor",
        None,
        "",
        PROTECTED.format("G=GND S=BATT_IN D=VBAT", "U3 SHT31 VDD=BATT_IN VSS=GND"),
    ),
    (
        "polarity-protection",
        "output for another board",
        None,
        "",
        SUPPLY + "J2 Conn_01x02 1=OUT 2=GND\nQ1 AO3401A@SOT-23 G=GND S=OUT D=+3V3\n"
        "U2 SHT31 VDD=+3V3 VSS=GND",
    ),
    (
        "no-supply",
        "fed by the LDO of another chip",
        None,
        "",
        SUPPLY + "U3 AXP192 VIN=+5V VLDO3=$own GND=GND\nC3 1uF $own GND\nU2 SHT31 VDD=$own GND=GND",
    ),
    (
        "no-supply",
        "converter that is fed at IN",
        None,
        "",
        SUPPLY + "U2 TPS5430 IN=+5V SW=$sw BOOT=$b VCC:power_in=$own GND=GND\nC3 1uF $own GND\n"
        "L1 10uH $sw OUT",
    ),
    (
        "missing-decoupling",
        "capacitor in front of a jumper",
        None,
        "",
        SUPPLY + "JP1 on +3V3 $vdd\nU2 SHT31 VDD=$vdd GND=GND",
    ),
    (
        "missing-decoupling",
        "timer that needs no capacitor",
        None,
        "",
        "J1 Conn_01x02 1=+5V 2=GND\nU1 ICM7555 VCC=+5V GND=GND OUT=A",
    ),
    (
        "missing-decoupling",
        "unused supply pin with a resistor to ground",
        None,
        "",
        SUPPLY + "U2 IN100 VDD=+3V3 VDDQ=$q GND=GND\nR1 10k $q GND",
    ),
    (
        "missing-decoupling",
        "ten chips on the rail of a module",
        "warning",
        "No capacitor from +3V3",
        "J1 Conn_01x02 1=+3V3 2=GND\nA1 MCU_Module:Arduino_Nano +3V3=+3V3 GND=GND\n"
        + "".join(f"U{n} SHT31 VDD=+3V3 GND=GND\n" for n in range(1, 11)),
    ),
    (
        "split-ground",
        "motor driver with a logic supply called VSS",
        None,
        "",
        SUPPLY + "U2 L297 VS=+5V VSS=VSS GND=GND\nJ2 Conn_01x02 1=VSS 2=GND\nC3 100nF VSS GND",
    ),
    (
        "wrong-pinout",
        "LM395 with the emitter in the middle",
        None,
        "",
        LAMP + "Q1 LM395P@TO-220-3_Vertical B=$b E=GND C=$load",
    ),
    (
        "wrong-pinout",
        "radio transistor in SOT-89",
        None,
        "",
        LAMP + "Q1 RD02LUS2@SOT-89-3 G=PWM S=GND D=$load",
    ),
    (
        "bootstrap-capacitor",
        "converter with the capacitor inside",
        None,
        "",
        buck("MPM3610", "BST=$boot"),
    ),
    (
        "feedback-divider",
        "diode behind the output",
        None,
        "",
        buck("TPS54202", "BOOT=$boot", below="12.1k") + "C3 100nF $boot $sw\nD1 SS34 +5V $out\n"
        "C9 10uF $out GND",
    ),
    (
        "flyback-diode",
        "contact of a relay",
        None,
        "",
        MCU.format("PA0=PWM") + "Q1 Q_NMOS_GSD G=PWM S=GND D=$lamp\nR1 10k PWM GND\n"
        "K1 Relay:G5V-1 A1=+5V A2=$coil COM=+5V NO=$lamp\nD1 1N4148 $coil +5V\n"
        "Q2 Q_NMOS_GSD G=PWM S=GND D=$coil",
    ),
    (
        "i2c-pull-up",
        "USB bridge with its own pull-ups",
        None,
        "",
        SUPPLY
        + "U2 CH341A VCC=+5V GND=GND SDA=SDA SCL=SCL\nU3 AT24C02 VCC=+5V GND=GND SDA=SDA SCL=SCL",
    ),
    (
        "i2c-pull-up",
        "Raspberry Pi with its own pull-ups",
        None,
        "",
        SUPPLY + "J2 Connector:Raspberry_Pi_2_3 3V3=+3V3 GND=GND GPIO2/SDA1=SDA GPIO3/SCL1=SCL\n"
        f"U2 SHT31 {SENSOR} SDA=SDA SCL=SCL\nU3 BME280 {SENSOR} SDA=SDA SCL=SCL",
    ),
    (
        "open-drain",
        "value of another part than the symbol",
        None,
        "",
        SUPPLY + "U2 Comparator:LM393!TC75W57FU OUT:open_collector=A VCC=+3V3 GND=GND\n"
        "U3 SHT31 VDD=+3V3 GND=GND ALERT:input=A",
    ),
    (
        "floating-input",
        "output that the symbol calls an input",
        None,
        "",
        SUPPLY + "U2 74HC14 VCC=+3V3 GND=GND 1A:input=A 1Y:output=B 2Y:input=\nR1 10k A GND",
    ),
    (
        "unusual-pin",
        "open reset of an AVR",
        None,
        "",
        SUPPLY + "U2 MCU_Microchip_ATmega:ATmega328P-A VCC=+5V GND=GND RESET/PC6=",
    ),
    (
        "wrong-transistor",
        "NPN transistor in the symbol of an N-channel MOSFET",
        "info",
        "SS8050 is an NPN transistor",
        LAMP + "Q1 Transistor_FET:IRLML6244!SS8050 G=$b S=GND D=$load",
    ),
    (
        "usb-c-cc",
        "socket that delivers power",
        None,
        "",
        USB_C.format("$1", "$2").replace("VBUS=+5V", "VBUS=VOUT1")
        + "R1 10k $1 VOUT1\nR2 10k $2 VOUT1\nR3 64k VOUT1 GND",
    ),
]


@pytest.mark.parametrize(
    ("rule", "severity", "text", "drawing"),
    [pytest.param(rule, s, t, d, id=f"{rule}: {what}") for rule, what, s, t, d in SPECIAL],
)
def test_special_cases(rule: str, severity: str | None, text: str, drawing: str) -> None:
    findings = [finding for finding in lint(drawing) if finding.rule == rule]
    if severity is None:
        assert findings == []
    else:
        assert [finding.severity for finding in findings] == [severity]
        assert text in findings[0].message
