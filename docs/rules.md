# Rules

<!-- Written by docs/make_rules.py. Change the texts in src/kicad_lint/rules. -->

kicad-lint has 50 rules. Each finding has one of three levels:

- **error**: the circuit will not work as drawn, or a part can break.
- **warning**: something is missing or risky, but the board may still work.
- **info**: worth a look. These are hidden unless you add `--show info`.

The level in this table is the usual one. Some findings of a rule can be higher or lower, and the
text of the rule says when.

If a finding is fine for your board, you can silence it in three ways:

- for one part: give the symbol a field called `kicad-lint` with the text `ignore no-supply`.
- for the whole project: write `ignore = ["no-supply"]` into `kicad-lint.toml`.
- for everything that is there today: save it once with `kicad-lint --write-baseline known.json`.
  With `--baseline known.json` you then see only what is new.

| Rule | Level | What it finds |
|---|---|---|
| [no-supply](#no-supply) | error | Chip on a rail that nothing feeds |
| [shorted-rails](#shorted-rails) | error | Two rails drawn as one net |
| [swapped-supply](#swapped-supply) | error | Supply pin on ground or ground pin on a supply |
| [regulator-voltage](#regulator-voltage) | error | Fixed regulator on a rail with another voltage |
| [regulator-capacitors](#regulator-capacitors) | error | Regulator without an input or output capacitor |
| [missing-decoupling](#missing-decoupling) | warning | Chip without a decoupling capacitor |
| [split-ground](#split-ground) | warning | Two grounds that are never connected |
| [wrong-rail](#wrong-rail) | error | Supply pin on a rail with another voltage |
| [i2c-pull-up](#i2c-pull-up) | warning | I²C line without a pull-up resistor |
| [swapped-lines](#swapped-lines) | error | Two lines of a bus are swapped or joined |
| [swapped-label](#swapped-label) | error | Net name and pin name disagree |
| [i2c-address](#i2c-address) | error | Two equal chips with the same I²C address |
| [swapped-uart](#swapped-uart) | error | Two serial outputs connected together |
| [open-drain](#open-drain) | warning | Open-drain output without a pull-up |
| [divider-voltage](#divider-voltage) | error | Divider gives more than the chip can take |
| [floating-input](#floating-input) | warning | Input left open |
| [led-resistor](#led-resistor) | error | LED without a series resistor |
| [reversed-polarity](#reversed-polarity) | error | Part connected the wrong way round |
| [shorted-part](#shorted-part) | warning | Part with both pins on one net |
| [base-resistor](#base-resistor) | warning | Transistor base driven without a resistor |
| [flyback-diode](#flyback-diode) | warning | Coil switched without a flyback diode |
| [high-side-gate](#high-side-gate) | warning | P-channel switch that never turns off |
| [capacitor-rating](#capacitor-rating) | error | Capacitor rated below its rail |
| [tvs-voltage](#tvs-voltage) | error | TVS diode that conducts all the time |
| [wrong-pinout](#wrong-pinout) | error | Symbol whose pin numbers do not fit the package |
| [reversed-transistor](#reversed-transistor) | error | Transistor the wrong way round |
| [polarity-protection](#polarity-protection) | error | Protection against reversed polarity the wrong way round |
| [wrong-transistor](#wrong-transistor) | error | Transistor type and symbol disagree |
| [gate-drive](#gate-drive) | warning | Gate voltage too low for the MOSFET |
| [bootstrap-capacitor](#bootstrap-capacitor) | error | Converter without a bootstrap capacitor |
| [missing-inductor](#missing-inductor) | error | Converter without an inductor |
| [catch-diode](#catch-diode) | error | Converter without its diode |
| [supply-voltage](#supply-voltage) | error | Supply voltage outside the limits of the part |
| [feedback-divider](#feedback-divider) | error | Feedback resistors set another voltage |
| [regulator-headroom](#regulator-headroom) | warning | Input voltage too close to the output voltage |
| [pin-voltage](#pin-voltage) | warning | Signal pin held above its limit |
| [logic-level](#logic-level) | warning | Logic levels do not fit together |
| [usb-c-cc](#usb-c-cc) | error | USB-C socket with wrong CC resistors |
| [crystal-capacitors](#crystal-capacitors) | warning | Crystal without load capacitors |
| [crystal-pins](#crystal-pins) | error | Crystal connected at the pins of its case |
| [esp32-enable](#esp32-enable) | error | ESP32 without a pull-up on EN |
| [esp32-strapping](#esp32-strapping) | error | ESP32 boot pin held at the wrong level |
| [esp32-input-only](#esp32-input-only) | error | ESP32 input-only pin used as an output |
| [esp32-flash-pins](#esp32-flash-pins) | error | ESP32 pin that belongs to the flash memory |
| [stm32-vcap](#stm32-vcap) | error | STM32 without a capacitor on VCAP |
| [stm32-boot0](#stm32-boot0) | warning | STM32 with BOOT0 open or high |
| [stm32f103-usb](#stm32f103-usb) | error | STM32F103 without the USB pull-up |
| [rp2040-pins](#rp2040-pins) | warning | RP2040 pin with a missing connection |
| [stm32-pins](#stm32-pins) | error | STM32 pin that cannot do its job |
| [unusual-pin](#unusual-pin) | info | Pin connected differently from other boards |

## no-supply

**error**: Chip on a rail that nothing feeds

A chip takes its supply from a rail, but nothing on that rail can deliver it.

Often the rail has two names, such as `3V3` at the regulator and `+3.3V` at the chip. KiCad
then makes two nets of it. Another cause is a capacitor in series with the supply pin, where
it should sit between the pin and ground.

Everything that could bring current counts as a source: connectors, modules, outputs, diodes,
switches, coils and resistors up to 1 kΩ. If no chip of a schematic has a source, it is a part
of a larger design, and the rule says nothing.

> Nothing feeds +3.3V, the supply of U2. There is also +3V3, which has a source.  
> *Connect +3.3V to +3V3.*

## shorted-rails

**error**: Two rails drawn as one net

One net carries the names of two rails, so the board connects them.

Mostly a wire runs through a pin or touches two power symbols. The rule compares only names
that cannot mean the same thing: a supply and a ground, or two different voltages.

> +3V3 and +5V are the same net.  
> *Find the wire or label that joins them and remove it.*

## swapped-supply

**error**: Supply pin on ground or ground pin on a supply

The supply pin of a chip is on ground, or its ground pin is on a supply rail.

Most chips do not survive this. Look for a mirrored symbol, or for a wire that ends one pin
too high or too low. The rule goes by the names of the pins, so it also finds symbols with a
wrong pin name. It looks at chips, modules and ESD protection arrays.

> U2 pin 2 (VSS) is a ground pin, but it is on +3V3.  
> *Connect it to ground.*

## regulator-voltage

**error**: Fixed regulator on a rail with another voltage

The part number of a fixed regulator says one voltage and the name of its output rail
another.

An AMS1117-5.0 that feeds `+3V3` puts 5 V on every chip of that rail. It is only a warning if
the voltage stands in the name of the symbol and not in the value, or if the two voltages are
close.

> U1 (AMS1117-5.0) gives 5 V, but feeds +3V3.  
> *Use the 3.3 V version, or rename the rail.*

## regulator-capacitors

**error**: Regulator without an input or output capacitor

A regulator has no capacitor at its input or output.

Many linear regulators start to oscillate without the output capacitor, and a switching
regulator needs both. A missing input capacitor is a warning, and so is a missing output
capacitor at old types such as the 7805.

A capacitor behind a coil, a switch or a few ohms counts too. The rule leaves out converters
with the capacitors inside, and types that are stable without any, such as the TPS732 and
TLV733P.

> No capacitor at the output of U1 (AMS1117-3.3).  
> *Add the output capacitor that the datasheet asks for, close to the pin.*

## missing-decoupling

**warning**: Chip without a decoupling capacitor

No capacitor to ground on the supply net of a chip.

A chip takes its current in short pulses, and the wires to the regulator are too long to
deliver them. Without a capacitor next to the chip its supply dips, and it can reset or send
wrong data.

The rule asks for one capacitor on the whole net and not for one at each pin, so it finds only
chips without any. A capacitor on the other side of a jumper counts too. Rails with a module on
them and fewer than ten chips are left out, because modules bring their own capacitors. For
LEDs with a controller inside, such as the WS2812B, it is an info.

> No capacitor from VDDA, the supply of U2, to ground.  
> *Place 100 nF from each supply pin to ground, right next to the pin.*

## split-ground

**warning**: Two grounds that are never connected

A chip uses two grounds, such as `GND` and `AGND`, and nothing connects them.

The current of one side then has no way back, or takes it through the chip. Two grounds have
to meet at one point of the board, for example in a net tie, a 0 Ω resistor or a ferrite bead.
The rule leaves out isolated chips, shields and the grounds behind an isolation barrier.

> AGND and GND are never connected, but U2 uses both.  
> *Join them at one point, for example with a net tie.*

## wrong-rail

**error**: Supply pin on a rail with another voltage

The name of a supply pin says one voltage, and its rail has a higher one or the other sign.

An example is a pin called `VDD_3V3` on `+5V`. A rail with less than the pin asks for is not
reported, because many chips allow it.

> U2 pin 1 (3V3) is meant for 3.3 V, but it is on +5V (5 V).  
> *Connect it to a 3.3 V rail.*

## i2c-pull-up

**warning**: I²C line without a pull-up resistor

SDA or SCL connects two chips, but no resistor pulls it up.

The chips on an I²C bus can only pull the lines low. A resistor to the supply has to bring
them back up, or the bus does not work. If a connector is on the bus, the resistors may sit on
another board, and the finding is only an info. Modules usually bring their own resistors, so
a bus with a module is left out.

How to choose the resistors: I2C Bus Pullup Resistor Calculation, Texas Instruments,
https://www.ti.com/lit/pdf/slva689

> SDA and SCL between U2, U3 and U4 have no pull-up.  
> *Add one resistor per line to the supply of the bus, 2.2 kΩ to 10 kΩ.*

## swapped-lines

**error**: Two lines of a bus are swapped or joined

Two lines that belong apart are on one net: SDA and SCL, D+ and D-, CANH and CANL, or MOSI
and MISO.

The names of the pins decide, not the names of the nets. A chip that joins its own D+ and D-
is left out, because charging ports do that on purpose.

A USB-C socket has each line twice, D+ at A6 and B6, and D- at A7 and B7. The two rows face
each other the other way round, so it is easy to join A6 with B7. The port then works only
with the plug one way round.

> SDA and SCL are swapped between U3 and U4.  
> *Connect SDA to SDA and SCL to SCL.*

## swapped-label

**error**: Net name and pin name disagree

A net is called SDA, but it goes to the SCL pin of a chip, or the other way round. The same
for MOSI and MISO at the data pins of an SPI chip: MOSI is the line into the chip, so it goes
to DI, SDI or SI, and MISO to DO, SDO or SO.

If all chips of the bus are swapped in the same way, the board works, and only the label is
wrong.

> I2C1_SDA goes to U3 pin 4 (SCL), which is the SCL pin.  
> *Swap the two lines at the chip, or fix the label.*

## i2c-address

**error**: Two equal chips with the same I²C address

Two chips of the same type share an I²C bus, and their address pins are connected alike.

Both then answer to the same address. Chips that the controller can wake one by one, for
example through XSHUT, are left out, because the program can give them different addresses.
Two chips without any address pin are a warning, because some types take a new address from
the program.

> U3 and U4 (TMP102) are on the same I²C bus with the same address pins.  
> *Set different addresses, use a second bus, or add an I²C multiplexer.*

## swapped-uart

**error**: Two serial outputs connected together

The TXD pins of two chips are on one line, and no RXD pin is.

Two outputs then work against each other, and neither chip hears the other one. TXD of one
side belongs on RXD of the other. Transceivers for CAN or RS-485 are left out, because they
name the pin after the signal of the controller.

> U2 pin 3 (TXD) and U3 pin 3 (TXD) are both outputs, on TX.  
> *Cross the lines: TXD of one chip goes to RXD of the other.*

## open-drain

**warning**: Open-drain output without a pull-up

An output that can only pull low drives an input, and nothing pulls the line up.

The input then never gets a clear high level. The type of the pin in the symbol tells whether
an output is open drain. Lines to a general-purpose pin of a controller are left out, because
the program can turn on a pull-up there.

> U2 pin 3 (ALERT) can only pull low, and nothing pulls ALERT up.  
> *Add a pull-up resistor of about 10 kΩ.*

## divider-voltage

**error**: Divider gives more than the chip can take

A voltage divider in front of a controller gives more than the supply of that chip.

Most inputs do not take more than the supply voltage. The rule needs the values of both
resistors and rails with a known voltage. It looks at microcontrollers and analog-to-digital
converters.

An example from a forum, where 20 kΩ and 10 kΩ make 5 V from 15 V for an ESP32:
https://forum.arduino.cc/t/reading-12-volt-battery-using-an-esp32/990657

> U2 pin 3 (PA0) gets 6 V from the divider on SENSE, but the chip runs on 3.3 V.  
> *Make R1 larger or R2 smaller.*

## floating-input

**warning**: Input left open

An input of a logic chip is open. It picks up noise, and the output switches at random.

An open input can also stay between low and high. Both transistors behind it then conduct, and
the chip gets warm. The rule covers CMOS logic such as the 74HC and CD4000 families. An open
input of an op-amp is an info. TTL chips such as the 74LS family are left out, because they
read an open input as high.

Read more: Implications of Slow or Floating CMOS Inputs, Texas Instruments,
https://www.ti.com/lit/pdf/scba004

> U3 (SN74HC595): nothing is connected to the input 5 (SRCLR). CMOS inputs must not be left open.  
> *Connect unused logic inputs to ground or to the supply. Connect the output of an unused op-amp to its negative input and put the other input on a fixed voltage.*

## led-resistor

**error**: LED without a series resistor

Nothing limits the current through an LED.

The rule follows the current from the LED to both sides, through diodes, switches and coils.
Between a supply and ground it is an error. It is a warning if a controller or a transistor
switches the LED: a controller pin limits the current a little, but often above what it is
made for. LED drivers and chips that the rule does not know are left out.

> Nothing limits the current through LED1, between +3V3 and GND.  
> *Add a series resistor, for example 1 kΩ for an indicator LED.*

## reversed-polarity

**error**: Part connected the wrong way round

A polarised capacitor, a diode or an LED is turned round.

A reversed electrolytic capacitor can burst, a reversed protection diode shorts the supply,
and a reversed LED stays dark. The rule reports an LED with its anode on ground or its cathode
on a supply, if nothing at the other end can go beyond that.

At a converter, the diode of a step-down type points from ground to the switch pin, and the
diode of a step-up type from the switch pin to the output.

Diodes for both directions, such as the SMAJ12CA, are left out. If the type of a protection
diode is unknown, it is a warning. The symbols of KiCad's library for one-way protection diodes
do not name the cathode. It is pin 1.

> D1 conducts from +5V straight to GND.  
> *Turn it round.*

## shorted-part

**warning**: Part with both pins on one net

Both pins of a part are on the same net, so it does nothing.

Mostly a wire runs through the symbol, or both ends have the same label. Resistors of 0 Ω are
left out.

> C3 has both pins on GND, so it does nothing.  
> *Look for a wire that runs through the symbol or a wrong label.*

## base-resistor

**warning**: Transistor base driven without a resistor

A logic output drives the base of a bipolar transistor directly.

Between base and emitter the transistor is a diode, so the output has to deliver all the
current it can. A resistor of about 1 kΩ limits it. Transistors with resistors inside, such as
the DTC and MUN types, are left out.

> U2 pin 3 (PA0) drives the base of Q1 without a resistor.  
> *Put a resistor of about 1 kΩ in front of the base.*

## flyback-diode

**warning**: Coil switched without a flyback diode

A transistor switches a relay or a motor, and no diode takes over the current when it turns
off.

The current in a coil cannot stop at once. It drives the voltage at the transistor up until
something gives way, and that is often the transistor. A diode across the coil lets the
current fade away.

> Q1 switches K1, but no diode is across the coil.  
> *Put a diode across the coil, cathode to the supply.*

## high-side-gate

**warning**: P-channel switch that never turns off

A controller drives the gate of a P-channel MOSFET whose source is on a higher voltage.

Such a transistor is off only while its gate is close to the voltage of its source. An output
of 3.3 V cannot lift the gate to 5 V or 12 V, so the load stays on.

An example from a forum, with an ESP32 and a load at 5 V:
https://forum.arduino.cc/t/ndp6020p-always-on-for-high-side-5v-switch-using-3v3-gpio/1166665

> Q1 cannot turn off: its source is on +12V (12 V), but U2 pin 3 (PA0) pulls the gate up to 3.3 V only.  
> *Drive the gate through an N-channel transistor and pull it up to the source.*

## capacitor-rating

**error**: Capacitor rated below its rail

The voltage written on a capacitor is lower than the voltage across it.

The rating comes from the value, such as `10u/6.3V`, or from a field with "voltage" in its
name.

> C3 is rated for 6.3 V, but has 12 V across it.  
> *Use a capacitor with a rating of at least 1.5 times the voltage.*

## tvs-voltage

**error**: TVS diode that conducts all the time

A TVS diode has a stand-off voltage below the rail that it protects.

It then conducts all the time and not only during a surge. The rule reads the voltage from
part numbers such as SMAJ5.0A, SMBJ12A and SMF24A.

> D1 (SMAJ12A) stands off 12 V, but it is on a 24 V rail.  
> *Use a type with a stand-off voltage above 24 V.*

## wrong-pinout

**error**: Symbol whose pin numbers do not fit the package

The pin numbers in the symbol of a transistor or diode do not fit its package.

The layout goes by the numbers, so two pins of the part end up swapped on the board although
the schematic looks right. For this reason the library of KiCad has more than one symbol for
the same transistor, such as `Q_NMOS_GSD` and `Q_NMOS_GDS`.

The rule knows the usual order in small packages such as SOT-23 and in power packages such as
TO-220. For TO-92 it takes the order from the datasheet. It says nothing if the wires are
swapped as well, because the board comes out right then.

> Q1 (MMBT3904): pins 1, 2, 3 are base, collector, emitter in the symbol, but base, emitter, collector in the package SOT-23.  
> *Use a symbol with the order BEC, or check the datasheet of the part.*

## reversed-transistor

**error**: Transistor the wrong way round

Drain and source, or collector and emitter, are swapped.

Every power MOSFET has a diode between drain and source. In a transistor that is turned round
this diode conducts all the time, so the load never turns off. A bipolar transistor hardly
amplifies in this direction. The rule leaves out transistors back to back and boards with a
negative supply.

> Q1 (AO3400A): the drain is on GND and the source on Net-(load). The diode inside the transistor conducts all the time.  
> *Swap the drain and the source.*

## polarity-protection

**error**: Protection against reversed polarity the wrong way round

A P-channel MOSFET at the input that should block a reversed supply is the wrong way round.

Its drain belongs to the input. The diode inside the transistor then blocks a reversed
voltage. With the source at the input, the diode lets it through to the chips. The board works
all the same as long as the polarity is right, so a test does not show the mistake.

Read more: Reverse Current/Battery Protection Circuits, Texas Instruments,
https://www.ti.com/lit/pdf/slva139

> Q1 (AO3401A) does not protect against reversed polarity: its source is at the input BATT_IN, so the diode inside it conducts when the input is reversed.  
> *Swap source and drain: the drain belongs to the input.*

## wrong-transistor

**error**: Transistor type and symbol disagree

The value names an N type and the symbol is a P type, or the other way round.

An example is the value AO3400A at the symbol of a P-channel MOSFET. One of the two is wrong.
An NPN transistor in the symbol of an N-channel MOSFET is only an info, because base, emitter
and collector have the same places as gate, source and drain.

> Q1: BC338 is an NPN transistor, but its symbol Q_PNP_CBE is another type.  
> *Correct the value or the symbol.*

## gate-drive

**warning**: Gate voltage too low for the MOSFET

The voltage at the gate is not enough to switch a MOSFET on.

The rule compares it with the highest threshold voltage in the datasheet. It is an info if the
gate gets less than the lowest voltage for which the datasheet gives an on-resistance: the
transistor conducts then, but nobody says how well. Many older power MOSFETs such as the
IRF540N want 10 V.

> Q1 (IRLB8721) may not switch on fully. U2 drives the gate, so the gate gets 3.3 V at most. The on-resistance is only given for 4.5 V and more.  
> *Use a MOSFET with an on-resistance given for this voltage.*

## bootstrap-capacitor

**error**: Converter without a bootstrap capacitor

A step-down converter has no capacitor from its BOOT pin to its SW pin.

The upper transistor inside needs a gate voltage above the input voltage, and this capacitor
delivers it. Types with the capacitor inside are left out.

> U1 pin 5 (BOOT) has no capacitor to U1 pin 3 (SW).  
> *Connect 100 nF between the two pins, as the datasheet shows.*

## missing-inductor

**error**: Converter without an inductor

The switch pin of a converter leads to no inductor.

Converters with the inductor inside are left out, and so are converters whose input is not
wired yet.

> U1 pin 3 (SW) is a switch output, but no inductor is connected to it.  
> *Add the inductor from the datasheet.*

## catch-diode

**error**: Converter without its diode

A converter with only one transistor inside has no diode at its switch pin.

When the transistor turns off, the current of the inductor has to go through this diode.
Without it the voltage at the pin jumps far beyond the supply or below ground. Many newer
types have a second transistor for this. The rule knows from the datasheet which type a
converter is.

> No diode at U1 pin 3 (SW). The LM2596S-ADJ has only one switch inside.  
> *Add the Schottky diode from the datasheet.*

## supply-voltage

**error**: Supply voltage outside the limits of the part

A part gets more voltage at its supply pin than its datasheet allows, or too little.

Above the absolute maximum it is an error, and outside the recommended range a warning. The
voltages come from the names of the rails, and the limits from a table that gives the page of
the datasheet for each of them. Parts that are not in the table are not checked.

> U2 (W25Q32JVSS) gets 5 V at VCC, but the absolute maximum is 4.6 V.  
> *Change the supply, or use a part that is made for this voltage.*

## feedback-divider

**error**: Feedback resistors set another voltage

The two resistors at the feedback pin do not give the voltage in the name of the rail.

The rule knows the reference voltage of common converters from their datasheets and calculates
the output. A difference of more than 8 % is a warning and of more than 15 % an error. It also
finds the fixed version of a converter with a divider that belongs to the adjustable one.

> U1 (TPS54202) is set to 3.71 V by its feedback resistors, but the rail is called +5V. There are 52.3 kΩ to the output and 10 kΩ to ground, the reference is 0.596 V.  
> *Correct one of the resistors, or the name of the rail.*

## regulator-headroom

**warning**: Input voltage too close to the output voltage

The input of a linear regulator is too close to its output.

A linear regulator needs a part of the voltage for itself, the dropout voltage. For old types
such as the AMS1117 this is more than 1 V. With less, the output drops. The rule takes the
dropout voltage at full load, so the regulator can still be fine with a small load.

> U1 (AMS1117-3.3) should make 3.3 V, but its input gets 4.2 V. It needs 4.6 V for full load.  
> *Feed it from a higher voltage, or use a regulator with a lower dropout.*

## pin-voltage

**warning**: Signal pin held above its limit

A signal pin is tied or pulled up to a voltage above its absolute maximum.

An example is a 3.3 V sensor on an I²C bus with pull-ups to 5 V. A direct connection is an
error. Through a resistor it is a warning, because the resistor limits the current, and the
chip often survives. The limits come from a table that gives the page of the datasheet for
each of them.

> U3 (MCP4725): SDA and SCL are pulled up to +5V (5 V), but the absolute maximum there is 3.6 V.  
> *Pull the pin up to the supply of the chip, or put a level shifter or a divider in between.*

## logic-level

**warning**: Logic levels do not fit together

An output goes higher than the next input takes, or not high enough for it.

The first case is a warning, for example a 5 V output at a chip for 3.3 V. The second is an
info, because it often works: a 3.3 V signal at a chip that runs from 5 V and asks for 3.5 V.

> U3 pin 4 (ECHO) of the HC-SR04 goes up to 5 V, but U2 pin 6 (IO34) takes at most 3.6 V.  
> *Run the driver from the lower supply, or put a divider or a level shifter in between.*

## usb-c-cc

**error**: USB-C socket with wrong CC resistors

A USB-C socket needs its own 5.1 kΩ resistor from each CC pin to ground.

A charger or a computer with a USB-C port switches the 5 V on only after it has seen these
resistors. Without them the board works with an A-to-C cable and stays dead with a C-to-C
cable. One resistor for both CC pins fails with cables that carry a marker chip.

The rule leaves out sockets with a chip or a jumper at the CC pins, plugs, and sockets that
only link two halves of a keyboard.

> The CC pins of J2 are open, so a USB-C charger gives no power.  
> *Connect each CC pin to ground through its own 5.1 kΩ resistor.*

## crystal-capacitors

**warning**: Crystal without load capacitors

The crystal of a controller has no capacitor to ground at one pin or at both.

A crystal is made for a certain load capacitance. Without it the clock runs a little too fast
or does not start. The rule looks only at chips that are known to need the capacitors, because
many others have them inside. Capacitors that are marked as not fitted count too.

> Y1 has no load capacitor on Net-(x1) and Net-(x2).  
> *Add the capacitors that the load capacitance in the crystal's datasheet asks for.*

## crystal-pins

**error**: Crystal connected at the pins of its case

The clock lines go to the wrong pads of a small crystal with four pads.

In these metal cans the quartz is between pads 1 and 3. Pads 2 and 4 are the case. If a clock
line goes to pad 2 or 4, while pad 1 or 3 is on ground, the clock does not run.

Source: ECX-1247, ECX-1637, ECX-2236, ECX-32, ECX-53B and ECX-64 datasheets, page 1, ECS Inc.

> XI and XO go to pads 2 and 4 of Y1. Those are the case: the quartz is between pads 1 and 3.  
> *Connect the clock lines to pads 1 and 3, and pads 2 and 4 to ground.*

## esp32-enable

**error**: ESP32 without a pull-up on EN

The EN pin of an ESP32 is open or has no pull-up.

The datasheets say that this pin must not float, and it has no pull-up inside. The usual
circuit is 10 kΩ to 3.3 V and 1 µF to ground, so that the chip starts after its supply is
stable.

Source: ESP32 Series Datasheet, page 14, and ESP32-WROOM-32E Datasheet, pages 11 and 39,
Espressif

> U2 pin 3 (EN) has no pull-up, so the chip may not start.  
> *Connect EN to 3.3 V through 10 kΩ and to ground through 1 µF.*

## esp32-strapping

**error**: ESP32 boot pin held at the wrong level

A resistor or a wire holds a boot pin of an ESP32 at the wrong level.

The chip reads a few pins at reset to find out how to start:

- ESP32: GPIO0 low waits for a download. GPIO12 high sets the flash to 1.8 V. GPIO2 high
  blocks the download over the serial port.
- ESP32-S2 and S3: GPIO0 low waits for a download. GPIO45 high sets the flash to 1.8 V. GPIO46
  high blocks the download over the serial port.
- ESP32-C3 and C6: GPIO9 low waits for a download. GPIO8 low blocks the download over the
  serial port.

A button at one of these pins is fine, because it is open at reset.

Source: ESP32 Series Datasheet, pages 22 to 24, and the chapter "Boot Configurations" in the
datasheets of the other types, Espressif

> U2 pin 5 (IO12) is held high at reset: the flash gets 1.8 V instead of 3.3 V and the module does not start.  
> *Remove the pull-up or use another pin.*

## esp32-input-only

**error**: ESP32 input-only pin used as an output

GPIO34 to GPIO39 of the first ESP32 cannot be outputs, and they have no pull-up resistors
inside.

The rule finds LEDs, transistors and inputs of other chips at these pins, and switches without
a pull-up resistor. The newer types such as the ESP32-S3 do not have this limit.

Source: ESP32 Series Datasheet, page 17, Espressif

> U2 pin 6 (IO34) cannot drive Q1 pin 1 (G): this pin is an input only.  
> *Move the signal to a pin that can be an output.*

## esp32-flash-pins

**error**: ESP32 pin that belongs to the flash memory

A pin of an ESP32 module is used although the memory inside the module needs it.

These are GPIO6 to GPIO11 in the ESP32-WROOM modules. In ESP32-S3 modules with octal PSRAM,
such as the N16R8, they are GPIO35 to GPIO37.

Source: ESP32-WROOM-32E Datasheet, page 12, and ESP32-S3-WROOM-1 Datasheet, page 12, Espressif

> U2 pin 7 (SD2): the memory inside the module uses this pin.  
> *Move the signals to other pins.*

## stm32-vcap

**error**: STM32 without a capacitor on VCAP

A VCAP pin of an STM32 has no capacitor to ground.

VCAP is the output of the regulator for the core, which needs the capacitor to be stable.
Larger types such as the STM32F4 and STM32H7 have this pin. The STM32F411 wants 2.2 µF at each
of two pins, or 4.7 µF if the package has only one.

Source: STM32F411xC/xE datasheet, page 66, STMicroelectronics

> U2 pin 3 (VCAP_1) has no capacitor to ground.  
> *Add the ceramic capacitor from the datasheet, usually 2.2 µF.*

## stm32-boot0

**warning**: STM32 with BOOT0 open or high

BOOT0 of an STM32 is open or always high.

The chip reads this pin at reset. If it is low, your program starts, and if it is high, the
boot loader does. An open pin can be read as either. Connect it to ground through 10 kΩ, and
add a button to 3.3 V if you want to use the boot loader.

> U2 pin 3 (BOOT0) floats, so the chip may start its boot loader instead of your program.  
> *Connect BOOT0 to ground through 10 kΩ.*

## stm32f103-usb

**error**: STM32F103 without the USB pull-up

The USB socket of an STM32F103 has no 1.5 kΩ resistor from D+ to 3.3 V.

This resistor tells the computer that a device is there. Many newer STM32 types have it
inside, but this one does not. The same goes for the GD32F103 and the APM32F103.

Source: STM32F103x8/xB datasheet, page 73, STMicroelectronics

> D+ from U2 pin 3 (PA12) to J2 has no 1.5 kΩ pull-up.  
> *Add 1.5 kΩ from D+ to 3.3 V. This chip has no such resistor inside.*

## rp2040-pins

**warning**: RP2040 pin with a missing connection

TESTEN of an RP2040 belongs on ground, and each USB line needs 27 Ω in series.

Many boards work without the two resistors, so that part is an info.

Source: RP2040 Datasheet, pages 13 and 14, Raspberry Pi

> U2 pin 3 (TESTEN) is not on ground.  
> *Connect it to ground.*

## stm32-pins

**error**: STM32 pin that cannot do its job

A line of a bus goes to a pin of an STM32 that does not have this function.

Every pin of an STM32 can do only certain jobs, and they differ from type to type. PB6 can be
the clock of I2C1 on an STM32F405, for example, but not on an STM32G431. The rule looks at
I²C, SPI, CAN, USB and the debug port. It takes the job from the net name or from the chip at
the other end, and compares it with the functions that the symbol of the STM32 lists. The
symbols of KiCad's own library have these lists. For other symbols the rule may stay silent.

If all lines of an I²C or SPI bus are at pins without the function, the bus can still work in
software. That is an info. So are MOSI and MISO swapped at a type that can swap them back, such
as the STM32H7.

Source: AN5543 Rev 5, page 3, STMicroelectronics.

> SDA goes to U2 pin 3 (PB6) and SCL goes to U2 pin 4 (PB7), but PB6 is I2C1_SCL and PB7 is I2C1_SDA.  
> *Swap the lines at the STM32, or use other pins.*

## unusual-pin

**info**: Pin connected differently from other boards

Nearly everybody else connects this pin of the chip in another way.

The rule compares the board with open-source boards that use the same chip. It speaks up if at
least nine authors have used the pin and at least 93 % of them did the same. This is a reason
to look into the datasheet and no proof of a mistake. A supply pin that is open or on ground
is a warning, everything else is an info.

> U2 (TP4056): pin 3 (PROG) has no resistor to ground. 18 of 19 other authors put one there.  
> *Look the pin up in the datasheet.*
