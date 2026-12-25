# SmartHomeShop.io for Home Assistant

[![Home Assistant Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=smarthomeshop&repository=home-assistant-integration&category=integration)
[![Latest release](https://img.shields.io/github/v/release/smarthomeshop/home-assistant-integration)](https://github.com/smarthomeshop/home-assistant-integration/releases/latest)

The official Home Assistant integration for SmartHomeShop.io devices. It turns
your water, energy and presence sensors into ready-to-use dashboards, a 2D/3D
floor plan with live presence, and Smart Energy that plans your battery, car
and appliances around energy prices and solar.

- **Device pages and Lovelace cards** for every SmartHomeShop.io product.
- **Floorplan Designer**: draw your home in 2D/3D, place your sensors and see
  where people are, live.
- **Room presence** from one or more radars per room, with room occupancy,
  temperature, humidity and CO2 entities.
- **Air advice** per room: when to open a window, for how long, and when
  airing does not help.
- **Smart Energy**: dynamic prices, Home Assistant Energy sync, home battery
  planning, Smart EV charging and Smart Loads.
- **Leak detection** for the water kits.
- Available in English, Dutch, German, French and Spanish.

https://github.com/user-attachments/assets/4ae4f82c-ce34-4ee5-94c5-f45d7761d2e5

## Contents

- [Supported devices](#supported-devices)
- [Installation](#installation)
- [Adding your devices](#adding-your-devices)
- [The SmartHomeShop.io panel](#the-smarthomeshopio-panel)
- [Floorplan Designer and presence](#floorplan-designer-and-presence)
- [Air advice](#air-advice)
- [Smart Energy](#smart-energy)
- [Lovelace cards](#lovelace-cards)
- [Updating](#updating)
- [Support](#support)
- [License](#license)

## Supported devices

| Device | What you get |
| --- | --- |
| **WaterP1MeterKit** | Electricity and gas from your P1 smart meter, plus water usage and leak detection |
| **P1MeterKit** | Electricity and gas readings from your P1 smart meter |
| **WaterMeterKit** | Water usage tracking and leak detection |
| **WaterFlowKit** | Flow monitoring for up to four water lines, with leak detection |
| **UltimateSensor** and **UltimateSensor Mini** | Room comfort (temperature, humidity, CO2, air quality) and radar presence |
| **CeilSense** | Ceiling-mounted presence and room sensing |
| **WallSense** | Wall-mounted presence and room sensing |

All devices run ESPHome and work fully local. A SmartHomeShop.io account is
only needed for Smart Energy prices and the solar forecast.

## Installation

### Marketplace (Home Assistant 2026.11 and newer)

SmartHomeShop.io is part of the default catalog of the Home Assistant
Marketplace.

1. Go to **Settings > Marketplace**.
2. Search for **SmartHomeShop.io** and open it.
3. Select **Install** and confirm the version.

Or open it directly in your Home Assistant:

[![Open the SmartHomeShop.io repository in your Home Assistant.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=smarthomeshop&repository=home-assistant-integration&category=integration)

Already installed it with HACS? Home Assistant 2026.11 moves it into the
Marketplace for you. Nothing changes: you keep your devices, settings and
updates.

### HACS (Home Assistant 2026.10 and older)

1. Open **HACS** and search for **SmartHomeShop.io**.
2. Select **Download**.
3. Restart Home Assistant.

### Manual

1. Download the latest [release](https://github.com/smarthomeshop/home-assistant-integration/releases/latest).
2. Copy `custom_components/smarthomeshop` into the `custom_components` folder
   of your Home Assistant configuration.
3. Restart Home Assistant.

## Adding your devices

Your device must already be online in Home Assistant through the **ESPHome**
integration.

1. Go to **Settings > Devices & services > Add integration** and search for
   **SmartHomeShop.io**.
2. Pick your product and the ESPHome device that belongs to it.
3. Check the summary and finish.

Repeat this for every device. The entities this integration adds end in
**(CC)**, so you can tell them apart from the ESPHome entities.

## The SmartHomeShop.io panel

After setup, **SmartHomeShop.io** appears in the sidebar. It has three parts:

- **Dashboard**: all your devices with live values. Open a device for its
  overview, settings, automations and, for radars, a live 2D/3D view of the
  detected people.
- **Floorplan Designer**: your home in 2D and 3D, with live presence.
- **Energy**: live energy flow, prices and all Smart Energy settings.

## Floorplan Designer and presence

Draw your rooms or import them (including Apple RoomPlan scans), place them on
floors and add doors, windows, mirrors and furniture. You can also upload your
floor plan as an image or PDF and trace it. If the sheet shows more than one
floor, drag a box around the floor you want and only that part is used, as
sharp as the original. **Trace walls** finds the rooms between the walls of
the drawing and the doors between them, in your browser, without an account
and without sending anything; it asks for the scale first. It works on walls
drawn as solid bands or as two lines, straight or slanted. On a drawing with
solid walls it also finds the windows: the stretches of wall drawn open with
lines or a light band in them. With a linked
SmartHomeShop.io account, **Recognise rooms with AI** reads the plan and adds
the rooms as a draft for you to check (the image is sent to SmartHomeShop.io
for this, only when you ask for it); rooms it finds that match the walls on
the image follow those walls exactly. Then place your
UltimateSensor, UltimateSensor Mini, CeilSense and WallSense radars where they
hang in real life. Administrators edit the plan; other users see the live view.

- **Coverage that follows your walls and doors.** A radar sees through an open
  door into the next room and stops at walls, also the ones you draw inside a
  room. Mark a door as closed to see what is left, or click it during the
  coverage test. The test person opens a closed door when walking through it.
- **Live positions** for LD2450, LD2460 and LD6002B radars. Presence-only
  radars such as LD2412 show presence for the whole room instead of a made-up
  position.
- **Several radars in one room.** A room is occupied as soon as one selected
  radar sees someone, and only clear when every selected radar reports clear
  for the clear delay. Missing or stale data gives unknown, never a false
  clear.
- **The map of your robot vacuum.** *Project > Use robot vacuum map* takes
  the map a robot vacuum drew straight from Home Assistant, from the image or
  camera entity of its integration. A Valetudo robot's map brings its rooms
  along, with their names and to scale. Any other map goes under the plan as
  an image: set the scale with two clicks and the rooms are found by their
  colours.
- **Lights follow presence.** A room that is saved and linked to a Home
  Assistant area can get an automation from its settings: the lights of that
  area go on when somebody is in the room and off after it has been empty for
  the minutes you choose, optionally only when it is dark outside. It is a
  normal automation that you can change in Home Assistant, and administrators
  only.
- **Save as image or PDF.** *Project > Save as image* gives a picture of the
  floor that is open, *Save as PDF* a page for every floor: the rooms, the
  sensors with what they cover and a list of those sensors.
- **Home Assistant room links.** Link each drawn room to its Home Assistant
  floor and area. The sensor picker then starts with the devices assigned to
  that area, with an explicit option to show every compatible sensor.
- **Room entities** for occupancy, temperature, humidity and CO2, ready for
  your automations. Climate can use the average, one primary sensor or stay
  separate per sensor.
- **Zones** for detection, exclusion and entry lines, sent straight to the
  radar. Mirrors can get reflection protection against ghost targets.
- **Radar settings** for a selected sensor: hardware settings, coverage
  calibration, sensor fusion and height mapping.

Cross-radar fusion is experimental and off by default. A built-in walk test
checks the overlap between radars before it can be turned on.

The radar firmware contract lives in the
[radar-mounting repository](https://github.com/smarthomeshop/radar-mounting).

## Air advice

Every room you drew gets advice on airing, worked out from the temperature,
humidity and CO2 measured by the SmartHomeShop sensors in that room, and from
the air outside. Window contacts, outdoor sensors and the thermostat can be of
any brand. You find it on the **Dashboard** of the panel, on Live Home in the
room itself, and as entities of the room.

What you do with it:

1. Open the window the card or the message names, for the minutes it says,
   and keep open the doors it names. When the card or a message says that
   too little fresh air comes in with somebody in the room, open the window
   wider if you can, or else just keep it open.
2. Close it when the card tells you to, for example with **Aired enough**,
   **Cool enough**, **Airing time is over**, **Time to close**, **Check the
   window** or **Close the window**. The airing is recognised by itself from
   a window contact or the measurements; when it is not, tap **Mark as
   aired**.
3. Not now? Tap **Pause reminders** on the card, or **Pause 1 hour** on the
   message. When a button on a card could not do its work, the card says so,
   and keeps saying it until you use a button on that card again or the card
   shows something else.
4. Rooms that share a window get one request: one message, one time, and the
   buttons count for all of them (see **Rooms that share a window** below).

In short, each room card shows one of these:

- **Air now** or **Air briefly**, with the minutes and which window to open.
- **Window needed**, on a room whose window another room needs while it does
  not ask to be aired itself (or its own reminders are paused): open it for
  that room. When that room measures too little to judge its own air, the card
  says what it lacks, for example only a temperature.
- **Airing**, with what is left, and then **Aired enough** (or **Cool
  enough**), **Airing time is over**, **Time to close**, **Check the window**
  or **Close the window**, with the reason.
- **Air is fine**, with when the next airing is due. The air as a whole is
  only called fine when both the CO2 and the humidity of the room are judged.
  A room that is judged on one of the two says which:
  - **CO2 is fine** when it reports no humidity, or a humidity without the
    temperature it takes to judge it.
  - **Humidity is fine** when it has no CO2, or when its CO2 is a number that
    stands still (see **Presence counts** below).
- **Keep windows closed** or **Wait before airing**, when airing would not
  help now, **Air when cooler outside** as a hint without an outdoor
  temperature, and **Warming up after airing** after an airing that stopped to
  keep the warmth in.
- **Paused** while you paused its reminders, or those of a request that
  needs its window. A paused room says so, whichever of **Air is fine**,
  **CO2 is fine** or **Humidity is fine** it would show otherwise.
- **No measurements** while its sensors report nothing, and **Not enough
  measurements** while they report only a temperature, or a humidity without
  the temperature it needs. The card says what the room reports and, under
  that, what to check. When nothing or only a temperature comes in, an
  administrator also gets **Open floor plan** there, where sensors are linked
  to rooms. A temperature alone only gives advice to cool down (**Air now**,
  **Air when cooler outside** or **Keep windows closed** in a hot room);
  otherwise the room shows **Not enough measurements**, never **Air is
  fine**. A room with CO2 and a humidity but no temperature still gets advice
  for its CO2, and its card says that its humidity is not judged. A room
  whose sensors reported before and are quiet now keeps what it knew of its
  CO2 (see **Presence counts** below). Its card points to those sensors in
  Home Assistant instead of to the floor plan, as nothing is to be linked
  there: a room without a CO2 sensor says that it is not known whether the
  room is in use, and a room that reports nothing at all says just that.
  When it is the room's CO2 sensor that went quiet while the room still
  reports something else, the card says what it still reports, like any room
  with too few measurements, and under it that its sensors are not reporting
  CO2 readings.

The details:

<details>
<summary><strong>When a room asks</strong></summary>

A room asks for fresh air from 1200 ppm CO2, more urgently the closer it gets
to 1600 ppm, and an airing then aims for about 650 ppm. The humidity levels are
under **Drying** and the temperatures under **Cooling down in summer**, below.

</details>

<details>
<summary><strong>Does airing help?</strong></summary>

The advice compares how much water the air holds inside and outside, taking the
outdoor air at the room's temperature, as it is once it comes in. Cold winter
air can dry a humid room even when it rains, as it holds little water once it
is warmed up inside. On a muggy summer day the air outside holds more water
than the air inside, and the advice tells you that opening a window does not
help. Hot outdoor air shrinks as it cools down inside, so a cubic metre of it
then holds more water than it did outside. Air that holds a little less water
than the room while it is outside can hold as much once it is in, and then does
not count as drying.

</details>

<details>
<summary><strong>Mould risk</strong></summary>

From the temperature inside and outside it estimates how damp the air gets
against the coldest spot of an outer wall. Mould grows where that stays above
about 80% for a long time, so the risk, and the advice to air for it, follow a
running average with a memory of about a day: recent hours weigh most and older
ones fade out, so one hot shower does not raise it. In the first day the risk
waits for six hours of readings and then says how many hours it is based on.
Time without readings does not count, and after a day without readings the
average starts again. A room that is dry again is not asked to air for a risk
of earlier that day; when the risk is still high while the room is dry, the
card says where it comes from. Tap the mould risk on a card to read what it
means and what lowers it. Tell it how well your home is insulated.

</details>

<details>
<summary><strong>How long</strong></summary>

A few minutes with frost, longer in summer. The time counts on every window of
the room that opens, so the advice asks you to open all of them. While you
heat, the time is kept short so the room cools down by no more than two degrees
(you choose that number), and the room asks you to close the window once it has
cooled that much. In hard frost that can be a single minute. Heating counts
while it is cold outside, or you link the switch or thermostat that tells. A
thermostat that is heating counts in heat, auto or heat and cool mode. One that
stays in such a mode all summer only counts while it is heating or while it is
cold outside, and one that pauses between bursts still counts for two hours
after it last heated, unless you switch it off. Until you pick one, or while it
is unavailable, the outdoor temperature decides.

</details>

<details>
<summary><strong>Done when the air is fresh</strong></summary>

With a CO2 or humidity sensor the room says it is aired enough once the
measurements show it, not just when the time is up. For the CO2 that is at 700
ppm with the standard limits. Once the room has said so on what its sensors
read, it goes on saying so while the CO2 stays in the range the room counts as
fine (under 800 ppm with those limits). A window that stays open with somebody
in the room then does not make the card go back and forth between **Airing**
and **Aired enough**. A reading or two above that range does not either, as
when somebody breathes close to the sensor: the room is aired again once four
readings in a row, a minute apart, lie above it (see **Fewer readings to go
by** for a sensor that reports less often).

- **Still stale.** The room asks you to keep the window open a little
  longer, within the limits under **How long an airing lasts**, and says
  about how many more minutes when the readings tell. They count to the
  level at which the airing is done.
  - For CO2 the minutes follow how fast the CO2 came down during this
    airing. A window that is open wider than the floor plan has it gets
    fewer minutes, and one that is open less wide gets more. When the
    sensor missed the start of the airing, or the reading has hardly
    moved yet, they follow the window as the airing was planned with.
  - For humidity the minutes always follow the window as the airing was
    planned with.
  - When both are still too high, the card says the longer of the two.
    When too little fresh air comes in to count the minutes for the CO2
    (see **Somebody in the room**), it gives no minutes, also when the
    humidity would have some. While you heat, it gives the minutes until
    the window closes instead (see **How long an airing lasts**).
- **Somebody in the room.** Who is known to be in the room goes on
  breathing while it is aired. The share of the air that the card shows as
  replaced is what the window itself did, with that breath taken out, so
  it is more than the drop of the CO2 alone would say. The minutes the
  card gives past the planned time count that breath too.
  - **Too little fresh air.** With somebody in, a window can bring in too
    little fresh air to get the CO2 down to the level at which the airing
    is done (700 ppm with the standard limits), or only very slowly. It
    gets no minutes that would never run out: the card says that too
    little fresh air is coming in and asks you to open the window wider
    if you can, or else to keep it open. Live Home says it in short
    (**Too little fresh air, open it wider**). Minutes that are nearly
    over (five or fewer) are left to run out.
  - **The room the window is in.** When the room that gets too little
    fresh air is aired through the window of another room, that other
    room is where the window can be opened wider. Its card asks for it
    and names the room it is for: open the window wider if you can, and
    keep it open while somebody is in there, not a little longer. Live
    Home says **Open it wider for** and the room. While you heat, both
    cards count down the same minutes until the window closes (see
    **How long an airing lasts**), and the card of the room with the
    window still asks to open it wider. That card has no bar of replaced
    air while it counts down: its sentence is about the other room, and
    the bar is that of the room the window is in.
  - **The bar under that sentence.** The bar of replaced air stays on the
    card when the readings show that the airing ends once the window has
    replaced nearly all of the air (95%, see the next point), and have
    shown that at four readings in a row, a minute apart. The bar then
    shows how far along the airing is, and the line under it says what
    to expect: **Aired enough** follows at about 95% if the CO2 is low
    enough by then. The readings so far say that it will be, for the
    window as it is and one person in the room (a presence sensor does
    not tell how many there are). It is no promise: a window that is
    closed further, or more people in the room, leave the CO2 higher.
    Where that is too high for the airing to end there, the bar is
    taken away once the readings show it. The bar is left out when the
    readings do not show such an end: the window leaves the CO2 above
    the range the room counts as fine, or only just in it, so that the
    airing goes on after the bar is nearly full. A bar that fills up
    would promise an end that does not come then. It is also left out
    while the airing waits for something besides the CO2, such as the
    humidity: the airing then goes on after the bar is full. And it is
    taken away again when the readings of the last minutes show a
    slower window than the airing as a whole does, as after the window
    was closed most of the way. That takes about ten minutes to tell,
    and four readings in a row that show it: a reading or two that
    stick out above the others do not take the bar away.
  - **How such an airing ends.** The sentence does not say that the air
    stays stale. Once the window has replaced nearly all of the air (95%)
    and the CO2 is clearly in the range the room counts as fine (under
    785 ppm with the standard limits: the range ends at 800 ppm, and a
    reading can be 15 ppm off), the window has done what it can with who
    is in the room. The room then says it is aired enough, with the CO2
    it came down to, and goes on saying so while the CO2 stays in that
    range (see **Done when the air is fresh**). A window that leaves
    the CO2 at those 785 ppm or higher keeps asking to be opened wider.
  - **You open it wider.** The CO2 then comes down faster. A card without
    minutes measures the window over the last five minutes, not over the
    whole airing, so the minutes it gives are those of the window as it
    is now. They come back about seven minutes after you opened it wider:
    once those five minutes show a window that gets the CO2 down to where
    the airing is done, have shown the same end at four readings in a
    row, a minute apart, and the CO2 still falls that way. A window that
    was opened wider for a few minutes and then put back brings no
    minutes back. A window that only just gets there gets no minutes
    back either, as a reading can be 15 ppm off; its airing ends as in
    the point above. When the room lost the readings of the last
    minutes (see **After a restart of Home Assistant**), it takes about
    eight minutes of new ones.
  - **What counts as a reading.** The room looks at its sensors once a
    minute, and a sensor may report less often than that. A value the
    sensor has not reported again is no new reading: each report counts
    once. With a sensor that reports every two minutes, the minutes
    therefore come back about eleven minutes after you opened the window
    wider instead of seven. With one that reports every five minutes or
    less often they do not come back: the airing ends when a report
    shows the CO2 at the level at which it is done.
  - **Fewer readings to go by.** Before a card stops counting, takes
    its bar away or goes back from **Aired enough** to **Airing**, the
    readings of the last five minutes have to say the same as the one
    of now: four in a row with a sensor that reports every minute,
    three with one that reports every two minutes, and two with one
    that reports every three or four. A sensor that reports every five
    minutes or less often has no reading in those five minutes. Its
    report before is asked in their place, so what the card says
    changes on two reports in a row and not on one.
  - **A draught or a breath at the sensor.** Close to an open window the
    CO2 at the sensor can drop by a hundred ppm or more for two or three
    minutes and then come back. Somebody who breathes close to the
    sensor makes it stick out above the rest of the room for as long.
    While it lasts, the first looks like a window that was opened wider
    and the second like a window that lets too little air in. The room
    therefore holds each reading against those of the last five
    minutes, and against how fast the CO2 was falling or rising over
    the ten readings before it. From each of them the CO2 is taken to
    have gone on at that pace at the most, and at half of it at the
    least, as a fall slows down. A reading that lies more than 30 ppm
    outside that (what two readings can differ by) for more than half
    of them is one the room does not go by. Through such a dip or spike
    the card goes on as it was: a card with minutes counts on with the
    minutes of the readings before it, a card without minutes gets
    none, the bar stays or stays away, and no airing ends on a dip. The
    fourth such reading in a row is taken as where the room is, as that
    is what a window that was really opened wider, or somebody who
    really came in, looks like. So when you open a window wider, a card
    with minutes goes on with the old ones for three readings and
    counts from the new ones at the fourth. A sensor that reports less
    often has fewer readings in those five minutes: with one that
    reports every two minutes the third such report in a row is taken
    as where the room is, and with one that reports every three or four
    minutes the second. Between two reports the room reads the last
    one again. That is no new reading, and it stays the dip or spike
    it was when the sensor gave it.
  - **What a dip or a spike can still do.** One of less than those
    30 ppm counts as a reading like any other. A card with minutes then
    shows a few more or fewer for as long as it lasts (three more for a
    reading that is 15 ppm high, six for one that is 30 ppm high), and
    close to the end of an airing a low one can end it a few minutes
    early. Readings that drift up for a few minutes without one of
    them sticking out show a slower window for as long: in readings
    logged in a home, the card once said 17 minutes where 7 were left.
    Telling a dip or a spike also takes a sensor that reports at least
    every four minutes. With one that reports every five minutes or
    less often, the CO2 of a room changes so much between two reports
    that neither can be told. One low report can then end an airing
    early.
    One high report does not change what the card says, but the
    minutes are those of that report until the next one: 62 where 50
    are left for a report that is 60 ppm high. An airing that ends on
    a low reading goes on saying it is aired enough while the CO2 is in
    the range the room counts as fine (see **Done when the air is
    fresh**).
  - **After a restart of Home Assistant.** The room stores the readings
    of the last twenty minutes with what it knows of the airing, so
    after a restart it goes on as it would have: the same card, the same
    minutes and the same messages. They are written when Home Assistant
    stops, and at least every ten minutes while it runs. When Home
    Assistant was away for more than two minutes, or stopped without
    writing them, the room has a break in its readings, and the first
    ones after it have too little before them to tell a dip or a spike
    by. For five minutes the room then says nothing new on its CO2. A
    card with minutes counts on to the end it showed, a minute less at
    every step, and waits at 1 minute when that end comes first. A card
    without minutes gets none. A card whose planned time ends in those
    minutes has no end to count on to: it asks to keep the window open a
    little longer, without minutes, until they are over. No airing ends
    on a CO2 reading, and a room that said it is aired enough goes on
    saying so. The limits for the warmth and for how long a window may
    stay open count as always. For five minutes more, a reading that
    lies away from the few since the break is not counted from either:
    which of them stuck out, the room cannot tell yet. An airing that
    would have ended in those first five minutes ends when they are
    over, or a minute or two later when a reading in them stuck out.
    Such a reading that is still there when they are over can also show
    more minutes for a few minutes after that (62 where 50 are left for
    one that is 60 ppm high). The same goes for a CO2 sensor that was
    unavailable for more than two minutes during an airing.
- **More than one person in the room.** A presence sensor tells whether
  somebody is in the room, not how many, so the minutes are those of one
  person. With more people in, the end of the airing keeps moving away.
  Once it has moved more than five minutes, at four readings in a row,
  the card says the same as for a window that brings in too little fresh
  air. It goes on saying that until the airing is done, or until the last
  five minutes show a window that gets the air fresh (see **You open it
  wider**), so it does not change its mind every minute.
  - A CO2 sensor does not read the same air the same twice, and close to
    the end of an airing a few ppm move the minutes a lot. The card
    therefore allows for a reading that is 15 ppm off either way before
    it takes the end to have moved. A sensor that goes up and down a
    little then does not make a window that does get the air fresh look
    too slow.
  - The price of that: with more people in, the card counts minutes a
    little longer before it says that too little fresh air comes in.
- **A sensor goes quiet.** When a sensor stops reporting during an airing,
  or the outdoor humidity is unknown so nothing shows the room got drier,
  the room says the planned time is over instead of calling the air fresh.
  A CO2 that is estimated from then on keeps the window open past that
  time while the estimate still asks for fresh air (see **Presence
  counts** below).
- **Nothing asked.** A window you open while the room asks for nothing
  gets the time of a routine airing. When that time is up, a CO2 reading
  under 800 ppm shows the air is fresh and the room says it is aired
  enough. Without such a reading, nothing measured the airing, so the room
  says the planned time is over.
- **Cooling down.** An airing to cool the room ends when the room is back at
  24 °C or when it is no longer cooler outside, whichever comes first, not
  on CO2, and says so. The card that asks for it names both, as its
  message does: open a window for as long as it stays cooler outside,
  until the room is down to 24 °C (a room that asks for another reason and
  is warm as well says how warm it is inside and outside next to that
  reason). While the window is open the card goes on naming both: keep it
  open while it stays cooler outside, until the room is down to 24 °C. At
  a window that other rooms cool down through, the card asks to keep their
  doors open until it is down to 24 °C there. The reading on the card
  shows how far along it is. With more than 24 °C outside, airing cannot
  get the room that cool, and the outdoor air is what ends it:
  - **No longer cooler outside.** The open window only cools while it is
    cooler outside. Once it is about as warm outside as inside, the card and
    the message say **Close the window** before the heat comes in; once it
    is more than half a degree warmer outside, to keep the heat out. An
    outdoor reading and a room's do not agree to the tenth of a degree, so
    up to half a degree warmer outside counts as just as warm. The advice to
    close holds until it is half a degree cooler outside again, so a reading
    that wavers around the room's temperature does not take the advice back
    and give it again. Once it is that much cooler again, the airing goes on
    and the message is taken off the phones. Should the outdoor temperature
    stop reporting while the room says to close, that advice stays as it is.
  - **At a shared window.** Clearly warmer outside than in a room lets the
    heat in, so that closes the window for every room at it; the card and
    the message of another room name the room it is warmer outside than, as
    their own reading need not show it. About as warm outside as in one room
    lets no heat to speak of in: that room cools no more, but the window
    stays open for a room that still needs air, and its card says for which
    room.
  - **A room behind the window.** A room without a window of its own gets
    its air through the room at the window. While that room is warmer than
    it is outside and still airs for itself, the open window cools it, and
    closing it would keep no heat out of the room behind it. So when it is
    warmer outside than in the room behind, that room is done, its card says
    it is warmer outside than in there but that the window still cools the
    room at it, by name, and the window stays open for that room. Once the
    room at the window is done, cools no more, or its temperature is
    unknown, the heat closes the window for both. It then stays closed until
    the room at the window is half a degree warmer than it is outside, so a
    reading that wavers does not close and open it in turns.
  - **Rooms linked through a hallway.** A hallway aired through two rooms
    links their windows, but the heat one of those rooms closes for is about
    its own window: closing the other one keeps no heat out of it. A room
    that is still warmer than it is outside goes on cooling through its own
    window, the hallway goes on being aired through that window, and only
    the room that is cooler than it is outside is asked to close. That also
    holds when the warmer room is done itself and its window stays open
    only for the hallway. A room that is not warmer than it is outside lets
    the heat in as well and closes with it.
  - **The room's temperature is gone.** When it is not reported for more
    than ten minutes, nothing can tell when the room is cool enough. A room
    that was stuffy when the window opened then waits until its CO2 is
    fresh; after that, or right away, the card shows **Check the window**
    and asks you to close it once the room feels cool enough, instead of
    keeping the airing open without an end. Administrators also see a line
    to check the room's SmartHomeShop sensors in Home Assistant.
  - **The outdoor temperature is gone.** When it is not reported for more
    than ten minutes, nothing can tell whether it is still cooler outside,
    so the card shows **Check the window** and asks you to close it once the
    air coming in no longer feels cooler. When the outdoor temperature comes
    back, the airing goes on, or the window closes because it is not cooler
    outside any more.
  - **No outdoor temperature at all.** A window you open on the hint **Air
    when cooler outside** starts an airing like any other. No reading was
    lost during it, so the room does not ask you to check the window; its
    card has a line that says to close the window once the air coming in no
    longer feels cooler. An outdoor temperature that turns up during the
    airing is used from then on.
- **Drying.** A drying airing aims 5 points below the highest comfortable
  humidity you set, or lower when the coldest wall needs it against mould.
  A room asks to be aired from about 8 points above that comfortable
  humidity; the settings show the exact level. When the air outside is too
  humid to get there, an airing dries the room as far as it can: once the
  room is about as humid as the air outside, longer would not help and the
  room asks you to close the window. A room that shares that window and
  still needs fresh air keeps it open, and the drier room waits for it: it
  says it cannot get any drier now, without a message to close.
- **Brief airings.** When the advice is to air only briefly (the air
  outside is more humid, or warmer on a hot day), the room asks you to
  close the window when those minutes are up and says why, even when the
  CO2 is not down yet.

</details>

<details>
<summary><strong>How long an airing lasts</strong></summary>

The advice plans at most 30 minutes. When the air is not fresh yet at the end
of the planned time:

- While you heat, an airing planned at those 30 minutes, or kept short so
  the room does not cool down too much, ends then. The message says so and
  asks you to air again a little later.
- While you heat, any other airing may go on for up to twice its planned
  time, and at least 10 minutes in all. It ends earlier when the room has
  cooled down by the most you allow. When the air would not be fresh by
  then, the minutes on the card are those until then, and the card says
  that the window closes after them to keep the warmth in and that the
  room is aired again a little later. When too little fresh air comes in
  with somebody in the room, it also asks you to open the window wider in
  those minutes, and Live Home says so too. Once they are up, the card
  and the message say the same: the air is not fresh yet, close the
  window now to keep the warmth in, and air again a little later. The
  card counted down to that close, so it shows as **Time to close**, not
  as a window that was left open.
  - A room whose own air is fresh by then, at a window that closes this
    way for a room aired through it, names that room: the air in the
    bathroom is not fresh yet, close the window now to keep the warmth
    in, and air again a little later. The one message of that window
    says the same.
  - A window that is still open that long after the air got fresh is only
    asked to close.
- Without heating, the room asks you to keep the window open until the air
  is fresh.
- An airing advised only briefly ends at its planned time, as above.

A room without its own readings follows the time of the request it is
aired in, and says when that time is over. When the CO2 sensor missed the
start of an airing, or the CO2 rises during an airing for humidity, its
readings still decide when the air is fresh.

</details>

<details>
<summary><strong>Warming up</strong></summary>

When an airing in the heating season stopped to keep the warmth in (it was kept
short, the room cooled down by the most you allow, or the window was open for
long), the room warms up first: for about 20 minutes, or until it is within
half a degree of where it started, but at least 10 minutes, so it is not asked
to open the window right after it was asked to close it; a room without a
temperature waits the 20 minutes. Then it asks again, with a shorter time as
long as the room is still cooler than before. Another short airing in between
does not reset where it started. A room without a window waits as well while a
room it is aired through warms up, and says which room it waits for.

</details>

<details>
<summary><strong>It learns your rooms</strong></summary>

After each airing it knows a little better how fast a room swaps its air and
how fast it cools down, and how fast CO2 and moisture build up again. From that
it tells you when the next airing is due, from the rise of CO2 and humidity.
The mould risk is not part of that forecast: it follows a whole day, not the
last hours. When somebody is known to be in the room while it is aired, its CO2
comes down slower than the air is replaced, by what that person breathes out.
The room then learns how fast the window itself swaps the air, with that breath
taken out of the drop, so an estimate that adds the person again counts them
once. The moisture a person gives off (about 45 grams an hour) is taken out of
the drop of the humidity the same way, so a room without a CO2 sensor that is
aired while it is in use learns its window as well. A CO2 or humidity that did
not fall with somebody in the room teaches nothing: more people than the
presence sensor can tell would make the window look slower than it is. Where
nobody knows who is in the room, the drop itself is what the room learns. An
airing during which the weather changed (more than 1.5 °C outside, or clearly
drier or more humid outdoor air) teaches nothing about cooling down or drying,
as those are worked out against the outdoor air; its CO2 still counts. The same
goes for a temperature or humidity that stood in for a missed reading as the
window opened, as the room was done or as the window closed: that value is
minutes old, so the room learns nothing about cooling down from a held
temperature and nothing about drying from a held temperature or humidity, and
still learns from its CO2.

</details>

<details>
<summary><strong>No window contacts needed</strong></summary>

A window contact in the room's area is used when there is one. Without it the
airing is recognised from the drop in CO2, or in cold weather from the room
cooling and drying at the same time. The same readings tell when it ended, and
a reading or two that goes missing does not end it. A sensor that reports less
often than about once a minute is followed on its reports: a value it has not
reported again is no new reading, so the minutes between two reports neither
start nor end an airing. Such an airing is noticed at the report that shows it,
timed halfway between that report and the one before, and ended where the
reports bottomed out. It counts as one airing, and its minutes are a careful
estimate: 15 for a window that was open for 16 with a sensor that reports every
five minutes, and 10 with one that reports every ten. With more than two and a
half minutes between the reports it began or ended between, how fast the room
airs is not learned from it. An airing that is shorter than the time between
two reports can be missed. In the settings of a room you choose the contacts of
its Home Assistant area (automatic), contacts you pick (up to twelve), or no
contacts. A room without a window follows the contacts of the rooms it is aired
through. You can also tap **Mark as aired**; while a window contact reports the
window open right now, the tap changes nothing: that airing is recorded
automatically once the window closes. The **Aired** button on a phone then
answers with a short message that says so. After **Mark as aired** or
**Aired**, a room without a window contact does not look for an airing in its
readings for 20 minutes: the window may still be open, and that is the airing
you just recorded, not a second one. When an airing was recognised from the
measurements, its card and the phone messages about it say so, and the room
offers **Window is closed** and **I did not air** to correct it. A room whose
window contact stopped reporting offers **Window is closed**; while its contact
reports the window open again, the airing goes on. Both buttons act only on the
airing the card shows: when that one ended and a new one began meanwhile, the
new one goes on and the card says so. When a window contact reported the airing
since, **I did not air** leaves it alone and the card says it goes on. **Window
is closed** also ends the airings that window was doing for other rooms: on a
room with a window, those of the rooms aired only through it; on a room aired
through one other room, that room's airing and those of the other rooms aired
only through it. The card names them above the buttons, and the button ends
only those it named. A ticked contact that Home Assistant no longer has, or
that is disabled there, keeps the window from counting as closed, so the room's
card names it (a disabled one by the name it still has) and links to the
settings to untick it. When no update came for 15 minutes during an airing
(Home Assistant was off, or the advice was switched off), the airing ends where
it was last seen and the room does not learn from it; a window still open
starts a new one. An airing in a room that loses its way to air it (the room it
is aired through is set to **No window that opens**, for example) ends at that
moment, also without learning from it.

</details>

<details>
<summary><strong>Rooms without a window</strong></summary>

The floor plan knows the windows and the doors between rooms. A bathroom or
hallway without a window is aired through the room next to it, and the advice
says which window to open and which doors to leave open. A room the floor plan
shows without any window, and without a door to a room with one, is more likely
a plan that is not finished than a room that cannot be aired: it is advised as
if it had a window, and its settings say **Window assumed**. Set **Window** to
**No window that opens** in its settings when it really has none. A window
drawn as **Fixed window** does not open either, so a room with only such
windows is aired through another room too. Windows from an Apple RoomPlan scan
are imported as windows that open, also those of a scan imported before this
version (see [Updating](#updating)); set one that does not to **Fixed window**
in the floor plan.

- **Choosing the room.** When no room to air it through can be found, the
  advice asks you to choose one under **Aired through** in the settings:
  - **The list.** The rooms its doors would air it through come first, then
    the other rooms a door leads to. **Show all rooms** adds the rest below
    them. The boxes keep their place while you tick.
  - **The line under it** says what a save does. With no room ticked that
    airs it, that is how it is aired: through which rooms by its doors (the
    nearest ones with a window that opens, at most two doors away), with a
    window that is assumed, or not at all. With such a room ticked, it says
    what leaving the boxes blank would give.
  - **Before you save.** The line and the tags follow the settings as they
    stand: set the room behind its door to **No window that opens** and the
    next room by the doors is named. When none is left, the room is marked
    **No way to air it**, or **Window assumed** when it follows the floor
    plan and no window is drawn there.
  - **How many.** Up to six rooms can be ticked. Where there are more to
    choose from, the settings say so, and a save with more is refused
    instead of cut short.
  - **A room without a window that opens** cannot air another room. A ticked
    one is marked **No window that opens**, and a save that ticks such a
    room waits until it is unticked or given a window that opens, drawn in
    the floor plan or set in its settings. One that was ticked before (a
    window was removed from the floor plan, say) stays marked and in view,
    and does not hold other changes.
  - **A room, contact or phone that is gone** stays listed, marked **No
    longer available**, until you untick it.
- **Nothing to choose.** When no other room has a window that opens yet, the
  card offers **Open floor plan** instead of **Choose a room**, and the
  settings say to draw a window or to set **Window** to **A window that
  opens** for a room next to it.
- **Until there is a way to air it.** The card of such a room that needs
  fresh air says it has no window, or that its windows are drawn as **Fixed
  window**, with a line under it: leave its door open, or choose a room to
  air it through, or draw a window. For windows drawn as **Fixed window**
  the line says what to do if one of them does open (set **Window** to **A
  window that opens**, or change its type in the floor plan) and otherwise
  to choose a room to air it through, and the card opens the room settings.
  Once **Window** is set to **No window that opens**, it is a room without a
  window like any other. When it does not ask, administrators get a line
  that says why the button is there. A drop in its readings (a door that was
  opened, for example) or a contact on its door is not taken for an airing,
  as there is no window to close afterwards: only **Mark as aired** counts,
  also while that door is open, and its settings say so.
- **Sharing a window.** Rooms aired through the same window agree on it: one
  room does not say close while the other still needs fresh air, and a
  reason to close that is about the window itself (the room got too cold or
  too warm, or the window has been open long enough in the heating season)
  counts for both, naming the room it is about. A room that still cools down
  through the window is not closed for the heat of a room behind it (see **A
  room behind the window** above). A hallway aired through two rooms closes
  both windows together, except for the heat of one room while the other
  still cools down (see **Rooms linked through a hallway** above).

</details>

<details>
<summary><strong>Cooling down in summer</strong></summary>

From about 26 °C inside the advice is to open the windows when it is at least 2
degrees cooler outside, until the room is back at 24 °C, and to keep them
closed while it is not. An airing that is going on lasts while it is cooler
outside at all, and asks to close the windows once it is not. Without an
outdoor temperature it shows **Air when cooler outside** as a hint: it is no
request to air, so it sends no message.

</details>

<details>
<summary><strong>Presence counts</strong></summary>

A room in use fills up faster. A presence sensor tells whether somebody is in
the room, not how many: the estimate, the share of the air and the minutes
count one person. With more people in, the room gets stale sooner and an airing
takes longer than the card says. For a room without a CO2 sensor the advice
estimates the stale air from how long somebody has been in the room. No reading
can then tell when that air is fresh again, so the advised time ends the
airing: the room says **Airing time is over**, not **Aired enough** (see
**Still asking when the time is up** below for the one exception). When the
presence sensor stops reporting, what it last said stands for ten minutes, like
any missed reading. After that nobody knows whether the room is in use, and
that is not an empty room: the estimate stands where it was, the card calls it
the **last estimate** and says why it is kept and which sensors to check, and a
room that asked for fresh air goes on asking until it is aired or the sensor
reports again. An airing still lowers the estimate.

- **While the window is open.** An estimate falls by what the open window
  replaces. Somebody who is known to be in the room goes on breathing
  meanwhile, so a slow airing of a room in use (a window on the tilt on a
  mild day without wind) comes down slower than the same airing of an empty
  room. When nobody knows who is in the room, only the window counts.
  Without a window contact an airing is noticed from the measurements a
  little after it began and a little after it ended, so its minutes are
  approximate.
- **Still asking when the time is up.** An estimate never shows that the
  air is fresh, but it does show that the room would ask for fresh air again
  soon after the window closes. While it is that high (from about 1130 ppm
  with the standard limits, the level down to which a room that asks keeps
  asking), the advised time does not end the airing: the room asks you to
  keep the window open and says about how many more minutes that takes
  with who is in the room, within the limits under **How long an airing
  lasts**, and says **Airing time is over** once the estimate is under
  that. A window that is too slow for the room in use does not get the
  estimate that low: for as long as the room is used, the card says that
  too little fresh air is coming in and asks you to open the window wider
  if you can, or else to keep it open.
- **A CO2 sensor that stops reporting.** A CO2 sensor that goes quiet in a
  room nobody is known to be in is treated like a presence sensor that
  does: after its ten minutes the last reading stands, so a stuffy room
  does not turn fresh by losing its sensor. The card then says that the
  sensors of the room are not reporting CO2 readings and calls the number
  the **last reading**. Once an airing or somebody in the room has moved
  that number, it is a last estimate. While a presence sensor still tells
  who is in the room, the estimate goes on from that reading as in a room
  without a CO2 sensor. The card says then, too, that the sensors are not
  reporting CO2 readings and that the CO2 is estimated. A CO2 sensor that
  never gave a reading is not called quiet: the room is told what a room
  without one is told.
- **Aired after the last reading.** A window that is open while the CO2
  sensor is quiet lowers that last reading by what the airing did in the
  minutes it was open, whether the ten minutes had run out or not. A short
  airing of a stuffy room therefore leaves a room that still asks for
  fresh air; after a long one it no longer asks. Only **Mark as aired**
  says that the room is fresh: the estimate then starts at fresh air
  (about 520 ppm). When an airing that was recognised from the measurements
  was none, **I did not air** brings the last reading back. What the
  sensor reads next counts at once.
- **Never Air is fine.** A room with a number that stands still and that
  asks for nothing shows **Humidity is fine** when its humidity and
  temperature are measured, on its card and as the state of its **Air
  advice** sensor. With nothing else that is judged it has no advice and
  shows **Not enough measurements**.
- **A room that reports nothing at all.** The number stands on the card
  while a temperature or humidity of the room still comes in. When nothing
  of the room reports any more, the room shows **No measurements** and asks
  for nothing, as any room whose sensors are offline. What was estimated or
  last read is kept meanwhile, an airing still lowers it, and it counts
  again as soon as a sensor reports.
- **A sensor taken out of the room.** When no sensor linked to the room
  measures CO2 or presence any more, nothing can bring the estimate up to
  date, so it is dropped and the room is judged on what it still measures.
  CO2 sensors that are set to **Keep separate** in the room's settings give
  the room no CO2 of its own, so they count as none here.

</details>

<details>
<summary><strong>Missed and faulty readings</strong></summary>

When a sensor misses a few readings, its last CO2, temperature or humidity
value stands for ten minutes, so a stuffy room does not look fresh for a moment
and an airing still ends on the measurements. During an airing the CO2 is then
estimated from the time the window is open. A reading no room can have, such as
0 ppm CO2 or 0% humidity, counts as a missed one, and so does a temperature
below -30 or above 60 °C, which the advice does not judge a room at (its
humidity formulas hold up to 60 °C). A humidity just over 100% counts as 100%.
With more than one sensor in a room a faulty reading is left out before their
readings are averaged, so one sensor saying 0 ppm does not halve the room's
CO2. When one of them stops or comes back, the average jumps without the air
changing: that jump is not taken for an airing, nor for CO2 or moisture
building up, and during an airing the readings are not compared with those from
before. The last comparable reading stands in, then the estimate, as for a
sensor gone quiet. An airing noticed without a window contact then goes by the
readings that are left; when none is left, as when the room's only sensor stops
or one of its two sensors that measure everything drops out, it ends ten
minutes after the last reading, where the readings bottomed out. That part of
the airing is not learned from.

</details>

<details>
<summary><strong>Steady advice</strong></summary>

Once a room asks for air it keeps asking for the same reason until that is
clearly better, so a reading that hovers around the limit does not ask again
and again: CO2 until it is a little below its limit, humidity until it is no
more than 4 points above the comfortable humidity, and heat until the room is
no more than 1 degree above where cooling starts. Only the reasons it asked for
are held this way: a request for fresh air in a room that is a little warm
stays an airing for fresh air, with its own time. The hint to air once it is
cooler outside stays put the same way.

</details>

The outdoor air comes from a weather entity, which is found automatically, or
from your own outdoor temperature and humidity sensors. A reading the outdoor
air cannot have (below -60 or above 60 °C, a humidity below 1%, a wind over 75
m/s) is no reading: the weather entity fills in for an own sensor, and
otherwise the value is unknown, as without a source. A weather entity with
such a reading is not the one found automatically while another one works.
When a chosen weather entity is removed from Home Assistant, the one found
automatically fills in until you choose another, and the settings say which
one. An outdoor temperature, humidity or wind that stops reporting keeps its
last value for ten minutes, as the readings of a room do, also over a restart
of Home Assistant. After that, while the advice has no outdoor temperature,
**Outdoor temperature is unknown** stands next to **Air advice** at the top of
the page, or under it on a phone; an administrator can press it to open the
settings. The advice also keeps an average outdoor temperature over about a
day, for the heating season and the mould risk. Until it has a day of
readings, that is the plain average of the readings it has, so one cold night
reading does not count for a whole day. Through a gap in the outdoor readings
it keeps that average for up to 12 hours; after that it counts as unknown
until the readings come back, and then it starts again from them. Open the
settings with the cog next to **Air advice** on the Dashboard (administrators
only). A save is only kept once Home Assistant has written it, and until then
the advice keeps running on the settings it had; when the write fails, the
settings dialog says so and those settings stay. A save only changes the
settings you changed in the dialog, so a save from another dialog or browser
in the meantime keeps its changes; when both change the same setting, the last
save counts. When a save is refused because of what the other one changed (the
room you ticked to air a room through was set to **No window that opens**
there, say), the dialog shows the settings as they are now with your own
changes kept, says that they were changed in another window or on another
device, and opens the room it is about.

### Notifications

Turn on notifications in the air advice settings to get a message on your
phone through the Home Assistant app. Tap a message to open the SmartHomeShop
panel at the card of that room. The messages:

- **Time to air**, with the reason and the number of minutes. To cool a room
  down it has no minutes: it says how warm it is inside and outside, and to
  open a window for as long as it stays cooler outside, until the room is
  down to 24 °C. A room that is stuffy and warm at once is told the same,
  with its CO2 as the reason and both temperatures next to it.
  Through another room, or at a window that several rooms cool down through,
  it names the rooms that have to get that cool. It has an **Aired** button,
  which records the airing (the advice keeps following the sensors), and a
  **Pause 1 hour** button. On the Dashboard you can pause a room for 1, 2, 4
  or 8 hours, and resume it.
- **Aired enough**, when the air is fresh again, or **Cool enough** after
  airing to cool down. When a sensor stopped reporting, the outdoor humidity
  is unknown, or the room asked for nothing and no CO2 reading shows fresh
  air, it says that the airing time is over instead. When the temperature of
  an airing to cool down stopped reporting, it asks you to check the window
  and close it once the room feels cool enough; when it is the outdoor
  temperature that stopped, to close it once the air coming in no longer feels
  cooler. When the readings come back while the window is still open and the
  room needs more air, such a message is taken off the phones (and sent again
  should the readings go once more), and **Aired enough** or **Cool enough**
  follows once the room is aired enough or cool enough.
- **Time to close the window**, when the airing went as planned: the time
  that was kept short for the warmth or for a brief airing is up, the room
  is as humid as the air outside, so airing does not dry it any further, or
  the heating season ends an airing before the air is fresh, as the card
  counted down to.
- **Close the window**, when the room cools down too far, when the window is
  left open too long in the heating season, when it gets warmer outside than
  inside (a short airing for fresh air on a hot day first gets its minutes),
  or when it is no longer cooler outside during an airing to cool down. Those
  last two are taken off the phones when it is clearly cooler outside again
  and the airing goes on, and sent again should the room say to close once
  more.
- **Open the window wider**, when the card has said for ten minutes on end
  that too little fresh air comes in through the window with somebody in the
  room (see **Too little fresh air**). It asks you to open the window wider
  if you can, or else to just keep airing, and while you heat it says in how
  many minutes it is time to close. With fewer than five minutes to go
  until then it is not sent any more: **Time to close the window** would
  follow before you could do anything with it. That also holds for a
  message that had to wait, for the end of the quiet hours or for a phone
  that could not be reached: it is sent only while there are five minutes
  or more to go. A phone that has the message keeps it in those last
  minutes, while the card still asks for it. It comes once per airing.
  With a sensor that reports every minute, the minutes come back about
  seven minutes after the window was opened wider, so whoever read the card
  and did so within a few minutes gets no message about it. With a sensor
  that reports less often the message can still come, and goes again once
  the minutes are back. It is taken off the phones as soon as the card no
  longer asks for it, also when what the card says next is a message you
  switched off or one that waits for the end of the quiet hours. When the
  room is aired through the window of another room, the message names that
  window.

Who gets them, and when:

- **Phones.** Messages go to the phones of the people who are at home, to
  every phone or to the phones you pick (up to twelve). "People who are at
  home" needs a phone linked to a person in Home Assistant (Settings, People);
  until one is, every phone gets the messages, and the settings say so.
- **Which messages.** Under **Send a message for** there are four boxes:
  **Time to air**, **Open the window wider**, **Aired enough** and **Close
  the window**. **Aired enough** also covers the **Cool enough**, **Airing
  time is over** and **Check the window** messages, and **Close the window**
  also covers **Time to close the window**; the settings say so too.
  **Open the window wider** has a box of its own, so you can switch it off
  and keep the others, or the other way round. A room does not ask again
  within the time you set, unless another room starts to need the same
  window: the message is then updated at once to name it. A room without a
  way to air it gets no message to open a window.
- **Quiet hours** keep the night silent (set both times the same to get
  messages at any hour): a message that falls in them waits, and is sent when
  they end if it still applies. A room that still needs air asks for it then.
  An **Aired enough**, **Time to close the window** or **Close the window**
  message comes right away only when the window was opened less than an hour
  ago, so a window you just opened is not forgotten. **Open the window wider**
  always waits for the end of the quiet hours: whoever sleeps beside a window
  on the tilt is not woken for that.
- **A phone that missed a message.** A message counts as sent to a phone once
  Home Assistant has handed it to that phone's notify service; whether the
  phone shows it is up to the phone and the app. A phone whose service did not
  take it is tried again on the next two updates, as long as the message still
  applies. After the third try the message counts as sent, so a phone that is
  switched off does not get a new try every minute, and the phones that got it
  are not sent it twice.
- **Check the phones.** A phone the last message could not be sent to is named
  on the Dashboard, for administrators, with **Check the phones**, which opens
  the settings at that line and the test message. It stays named until a
  message, or a test message, reaches it. A phone that is unticked under
  **Chosen phones**, or any phone while the messages are off, is not named,
  since no message would go to it; in the settings the line follows the ticks
  as you change them. A test message also goes to the phones named there,
  wherever their owner is, unless one is unticked under **Chosen phones**.
- **The buttons** of a message act for the rooms that message named: when a
  phone missed a newer message that names more rooms, **Aired** or **Pause**
  on the older one leaves those rooms alone. The rooms of the last eight
  requests of a room are kept; on a message older than that, the buttons act
  for the room in its title alone. **Aired** counts once per message: pressed
  on a second phone, again later, or after the room was marked as aired on its
  card or its airing ended by itself, it adds nothing. Pressed on an older
  message after a newer one, it counts only for the rooms not aired since the
  older message was sent.
- **Taken off the phones.** When the advice of a room is turned off, its
  message is taken off the phones, and the buttons of a copy that is left do
  nothing. When you switch **Send notifications** off, the messages still on
  the phones are taken off as well, and no new ones are sent. A message is
  also taken off once it is answered: when the airing starts or ends, when it
  is marked as aired or paused, and for a message to air once no room it asked
  for still asks, for example when the air got better without an airing being
  recognised; the time before the room asks again still counts from that
  message. A phone that did not take that is tried again on the next two
  updates, the same as for sending, unless a new message of the room came
  first.

<details>
<summary><strong>Rooms that share a window</strong></summary>

Rooms aired through the same window get one request. Rooms without a window
that are aired through the same room, and a hallway aired through two rooms,
join the same request too:

- **One message per window.** Each window that a request needs gets one
  message, from the room with that window, which asks you to keep the doors
  open to the rooms aired through it. A room without a window stays silent
  while the room with its window asks for it; otherwise it sends its own
  message and names the windows it needs. When its airing ends and the room
  with its window does not say the same (**Aired enough** or **Close the
  window**), it sends that message itself.
- **One time.** The time is that of the room that needs it longest, but no
  longer than any room in the request may be aired. While you heat, the room
  that would cool down too far first sets the end, and the message names it
  ("longer would cool Bedroom too far"); otherwise the longest airing does. A
  room that needs cooling makes it open-ended: keep the window open while it
  is cooler outside, until that room is down to 24 °C. The message names that
  room, also when it comes from a room that asks for another reason.
- **The same everywhere.** The cards, Live Home, the `shared_minutes`
  attribute and the airing that starts when you open the window follow that
  time, so the window does not close earlier than the message said. The
  cards ask to keep the same doors open as the message, and a room whose time
  another room keeps short says which room. When that time is up, the message
  to close names that room. A request kept open to cool a room is not cut
  short by the brief airing of another room at that window. A room whose
  window the request needs shows **Window needed** on its card, with the
  rooms behind it, the minutes and the doors to keep open, and below that how
  its own air is, also when it would keep its windows closed itself and why,
  or when it needs fresh air too but its own reminders are paused.
  In Live Home it says to open the window for those rooms.
- **For all of them.** **Aired** and **Pause 1 hour** on any message of the
  request, **Mark as aired** and **Pause reminders** on the card of any room
  in it (including the room whose window the request needs), and the **Mark as
  aired** button entity of such a room, count for every room in it: the rooms
  that ask and the room whose window they need. The card says which rooms, and
  its buttons act only for those: a room that joined the request since the
  card was shown is left alone. A message names the rooms its buttons count
  for that it does not name already, also the room whose window it needs.
  While one of them is busy, the card you pressed says what is being done, for
  example "Recording the airing for Bijkeuken, Gastentoilet and
  Gastenkamer...", and the other cards of the request wait and say which card
  they wait for. After a tap the card says which rooms were recorded or
  paused, and which of them still need fresh air when their sensors still ask,
  or that they are still too warm when they only ask to cool down. When the
  advice of the room was turned off in the meantime, it says so, for example
  "Air advice was turned off for Bedroom." An administrator gets the link
  **Open the room settings** next to it, to turn it on again. Rooms paused
  together resume together, and the room whose window they need shows
  **Paused** with them.
- **A window room paused on its own.** A room with a window that was paused
  on its own still shows **Window needed** when a room behind it asks, also
  when it asks for air itself, as that room's request is not paused, and says
  until when its own reminders are paused. **Turn its own reminders on**, on
  that line, ends its own pause and nothing else. A pause of the request, from
  any card or message of it and also from that room's own card, does not
  shorten a longer pause that room had on its own: it keeps that pause, and
  Resume on the request does not end it. **Mark as aired** on the request
  records the airing of that room as well, and that ends its own pause: the
  room was just aired. A room that is paused again on its own, or aired,
  leaves the rooms it was paused with, so their Resume no longer ends its
  pause.

</details>

**Send a test message** in the settings shows which phones get the messages
right now, by the name they have in the app, with the settings as they are on
screen. When nobody is home it offers to send the test to every phone instead,
without changing the setting.

### Entities, actions and events

Each room gets these entities on its room device: **Air advice**, **Mould
risk**, **Last aired**, **Next airing**, **Air exchange time**, the binary
sensors **Airing recommended** and **Airing**, and a **Mark as aired** button.
**Air exchange time** is the estimated number of minutes an open window needs
to replace about two thirds (63%) of the air in the room; after twice that
time about 86% is replaced. It follows from the window, the size of the room,
the temperatures inside and out and the wind, corrected by what the room
learned during earlier airings. It says how quickly the room airs right now,
not how long to air it.

**Air advice** says what the card says. Its plain states, with the key an
automation sees, are **Air is fine** (`ok`), **Air now** (`air`), **Air
briefly** (`air_briefly`), **Wait before airing** (`wait`), **Keep windows
closed** (`keep_closed`), **Airing** (`airing`), **Aired enough**
(`aired_enough`), **Close the window** (`close_window`) and **Warming up after
airing** (`warming_up`). These states have a word of their own:

- **CO2 is fine** (`co2_fine`) instead of **Air is fine**: only the CO2 of
  the room is judged. It reports no humidity, or a humidity without the
  temperature it takes to judge it.
- **Humidity is fine** (`humidity_fine`) instead of **Air is fine**: only
  the humidity of the room is judged. It has no CO2, or its CO2 is a number
  that stands still.
- **Airing time is over** (`airing_time_over`) instead of **Aired enough**:
  the clock ended the airing, so nothing measured that the air is fresh. That
  is when a sensor stopped reporting, the outdoor humidity was unknown, the
  CO2 was only estimated from presence, the room has no readings of its own
  and followed the time of its request, or the room asked for nothing and no
  CO2 reading showed fresh air.
- **Cool enough** (`cool_enough`): after airing to cool down.
- **Check the window** (`check_window`): the temperature of an airing to cool
  down stopped reporting, or the outdoor temperature it counted on.
- **Air when cooler outside** (`air_when_cooler`): the hint to cool the room
  down later, while the outdoor temperature is unknown.
- **Wait before airing** (`wait`): airing would not dry the room right now,
  as the outdoor air is not drier. Also a room without a window while a room
  it is aired through warms up; its `warm_up_rooms` attribute names them.
- **Window needed** (`window_needed`): a room that does not ask itself while
  a request needs its window for the rooms aired through it. **Airing
  recommended** stays off there, as the room itself does not ask. A room that
  asks but whose own reminders are paused shows it too.
- **Time to close** (`time_to_close`): the window closes as planned. The
  planned time or limit is reached (`close_reason` `limit` or `brief`), the
  outdoor air no longer dries the room (`humid`), or the heating season
  ends an airing before the air is fresh, in this room or in another room
  at the same window (`long` with `unfinished` on or with rooms in
  `unfinished_for`, see **Airing** below). **Close the window**
  (`close_window`) is for the other reasons; the `close_reason` attribute
  says which.
- **Paused** (`paused`): paused reminders hold back a request. The
  `snoozed_until` attribute says until when.

**Airing** has the airing as its attributes: when it started, the minutes it
is open and was planned for (`planned_minutes`), the share of the air
replaced (`replaced`) and the `remaining_minutes`. Those are a number while
the card counts minutes down, 0 once the room is aired enough or the window
is to close, also when that comes before the planned time or is for another
room at the same window, and empty while nothing tells how long the airing
still takes. What it says past the planned time:

- `unfinished`: the planned time has passed and the airing has not reached
  what it was for yet. It is the state of this moment, not a record of the
  planned end: it goes off when the air gets fresh, and it stays on once
  the window is to close with the air still not fresh.
- `extended`: the same while the window is to stay open. It is off once the
  room asks you to close the window, for itself or for another room at the
  same window, and so are `closes_first`, `unreachable`, `open_wider` and
  `settles` below.
- `closes_first`: the `remaining_minutes` are the ones until the window
  closes to keep the warmth in, not until the air is fresh.
- `unreachable`: too little fresh air comes in with who is in the room to
  count minutes. There are none then, also when the room is aired for its
  humidity as well and that would have some.
- `open_wider`: the same, and also on while `closes_first` counts down the
  minutes until the window closes. It is what the card and Live Home ask
  you to open the window wider on.
- `settles`: on with `unreachable` when the readings show a window that
  has the CO2 in the range the room counts as fine by the time `replaced`
  reaches 95%, and have at four readings in a row, while the CO2 is all
  the airing still waits for. It says what to expect with the window and
  the people in the room as they are, and is no promise: the airing then
  ends there, and the card shows the bar of replaced air under its
  sentence. It is off for a window that gets the CO2 into that range
  later than that or not at all, and it goes off when the readings of the
  last minutes no longer show such a window.
- `unfinished_for`: the other rooms at the same window whose air is not
  fresh when the heating season ends the airing, while the air of this
  room itself is. A room whose own air is not fresh says so with
  `unfinished` and has no rooms here.

The window is to close with `close_reason` `long`: with `unfinished` on, or
with rooms in `unfinished_for`, that is an airing the heating season ended
before the air was fresh (**Time to close**). `long` with `unfinished` off
and no rooms in `unfinished_for` is a window that was left open (**Close
the window**).

**Air advice** stays available as **Window needed** and during an airing, also
in a room without readings of its own. When the room shares a window with
other rooms, the `shared_minutes` attribute of **Air advice** and
**Recommended airing time** holds the time of their one request; the state of
**Recommended airing time** stays the room's own time. A room that would air
briefly shows **Air now** when that one request airs it longer. These are off
at first and you can turn them on in the entity settings: **Airing need**,
**Recommended airing time**, **Estimated humidity at the wall**, **Absolute
humidity**, **Dew point**, **Airing time today**, **Airings today** and
**Outdoor absolute humidity**. **Airing time today** and **Airings today**
count the airings that ended today: one that ran over midnight counts whole
for the new day. One found afterwards to have ended before midnight is left
out of the new day's count; the day before was already closed, so it is not
added there either. **Outdoor absolute humidity** is the air as measured
outside; the advice compares it with the room at the room's temperature. When
you turn the advice off for the home or a room, these entities stay in Home
Assistant as unavailable, with the names, entity IDs and sensors you turned
on, and come back as they were when you turn it on again. They are removed
when the room is deleted.

Three actions: `smarthomeshop.mark_room_aired` marks the rooms you name as
aired (a room whose window contact reports the window open is left out, and
the action fails when that leaves nothing), `smarthomeshop.pause_air_advice`
(**Pause air reminders**) pauses the reminders to air the rooms you name or
every room, and
`smarthomeshop.reset_air_learning` makes the rooms you name, or every room,
start learning again. Resetting is for administrators and automations. The
first two leave out the rooms without air advice (switched off for the home
or for that room); resetting also works for those, so what a room learned
can be forgotten before you switch it on again. Each fails when nothing is
left to do; resetting rooms that learned nothing yet says so.

For your own automations the event `smarthomeshop_air_advice` fires with a
`type` of `airing_recommended`, `airing_started`, `aired_enough`,
`close_window` or `airing_finished`, together with the `room_id` and
`room_name`, and the `state`, `reason` and `minutes` of the room after the
change, also for an airing you mark or end by hand. The `state` of an event
is the plain state of the advice: `ok`, `air`, `air_briefly`, `wait`,
`keep_closed`, `airing`, `aired_enough`, `close_window`, `warming_up` or
`unknown`. It does not use the words of their own that the **Air advice**
sensor has, such as `time_to_close` or `airing_time_over`; `close_reason` and
`measured` below tell those apart. `minutes` is the room's own advised time;
`shared_minutes` is the time of the one request when the room shares a window
with other rooms, and empty otherwise. What each type adds:

- `airing_started` and `airing_finished`: the `source` (`window`, `detected`
  or `manual`).
- `close_window`: the `close_reason` (`cooled`, `limit`, `brief`, `long`,
  `heat`, `not_cooler` or `humid`). `heat` is warmer outside than inside;
  `not_cooler` is an airing to cool down while it is about as warm outside as
  in the room, up to half a degree warmer. `unfinished` says whether the air
  of the room was still not fresh, and `unfinished_for` lists the other
  rooms at the same window whose air was not (an empty list when there are
  none). With `long`, either of them means an airing the heating season
  ended, not a window that was left open.
- `aired_enough`: whether it was `measured`. It is false when the time
  decided, so nothing measured that the air is fresh: a reading, the outdoor
  humidity, or the room or outdoor temperature of an airing to cool down was
  missing, the room's CO2 is only estimated from presence, or the room asked
  for nothing and no CO2 reading showed fresh air. Should the readings come
  back and later show the room aired enough, a second `aired_enough` follows
  with `measured` true; each comes at most once per airing.
- `airing_finished`: how long the window was open in `aired_minutes`, whether
  the airing `counted` and whether the room `learned` from it.
  - **Mark as aired** with no airing going on: `aired_minutes` 0 and
    `learned` false, as nothing tells how long the window was open.
  - **Mark as aired** or **Window is closed** during an airing: that airing
    is finished with its own minutes, and the room can still learn from it.
    The `source` is `manual`.
  - **I did not air**: `aired_minutes` 0, `counted` false and `learned`
    false.

A paused room fires no `airing_recommended`: it fires when the pause ends and
the room still asks.

```yaml
triggers:
  - trigger: event
    event_type: smarthomeshop_air_advice
    event_data:
      type: airing_recommended
actions:
  - action: notify.notify
    data:
      message: "{{ trigger.event.data.room_name }} needs fresh air."
```

### What it does not know

- **Inner doors.** A room aired through another room counts on the doors on
  the way being open, as the advice asks. It cannot see whether they are.
- **Cross ventilation and wind direction.** Windows on opposite sides of the
  home air a room faster than one window. The advice does not plan for that
  or for where the wind comes from, but it learns how fast each room really
  airs, so a draught you always make, or a window you always tilt, ends up
  in the times it gives.
- **A door or a window.** Without a window contact an airing is recognised
  from the readings. A door opened to a room with fresher air, say a bedroom
  door after a night with it shut, can look the same. The card and the phone
  message say the airing was recognised from the measurements: tap the message
  to open the card, then **I did not air**, and it is dropped. A window
  contact in the room takes the doubt away.
- **Stairs.** Air is not followed from one floor to another: the floor plan
  only finds the way to a window through doors on the same floor.
- **Other sensors in the room.** Temperature, humidity and CO2 of a room come
  only from the SmartHomeShop sensors linked to it.

The advice is an aid for a healthy home. It does not replace mechanical
ventilation and it is not a safety system for gas or smoke.

## Smart Energy

Connect your SmartHomeShop.io account under **Energy > Settings** to get
dynamic prices and the solar forecast, and pick the P1 meter Smart Energy
should use. From there you can:

- **Sync Home Assistant Energy** with your meters, so the Energy dashboard is
  set up for you.
- **Plan your home battery** around prices, solar and your normal house load,
  on a dynamic and on a fixed contract.
- **Charge your car with Smart EV**: up to eight vehicles, ready by a time you
  set or the next calendar event, using cheap hours and solar.
- **Run appliances with Smart Loads**: up to sixteen washing machines,
  dishwashers, boilers, heat pumps or switches, planned before a ready-by time.
  It learns how long each one runs.
- **Use ready-made automations** and price-based schedules for any device.

### Your home battery

The battery page answers three questions: what does your battery do now, why,
and what comes next. You see the plan per hour with the electricity price, what
it saves you and how full the battery will be. It works on a dynamic and on a
fixed contract.

**Set it up in three steps**

1. Go to **Energy > Settings > Sources** and choose the level sensor and the
   power sensor of your battery, and your solar sensor. The power sensor matters:
   without it the plan cannot learn what your house uses, and your main fuse is
   watched less well. The page shows what your battery does now according to that
   sensor. Is it the other way around in real life? Then turn on **Read the sensor
   the other way around** there.
2. Go to **Energy > Settings > Battery**, press **Set up** and fill in how much
   fits in your battery and how fast it charges and supplies. You also see the
   size of your main fuse there. That is 25 A until you change it, so compare it
   with your meter cupboard. You change it in Home Assistant under **Settings >
   Devices & services > SmartHomeShop.io**: press the gear at your P1 meter. The
   field is called **Main fuse per phase**.
3. Start with **Advice only**. Happy with the advice? Do a **Practice run** and
   look in the logbook which commands would be sent. It has a new line for every
   change, not for every check. Then choose **Automatic** and tell how your
   battery is controlled.

**The sun of the coming hours**

Are your solar panels in your SmartHomeShop.io account? Then the plan uses that
forecast by itself, and you can leave **Solar forecast** on the Sources tab empty.
A sensor you choose there needs a value for every hour. A sensor with one number
for the whole day cannot be used, and the page tells you so. Some services have one
sensor for today and another one for tomorrow. Then the plan knows only that one
day, and takes the other days from your account if your solar panels are in it.
Without a forecast the plan does not count on sun that is still coming.

**What the battery can do**

Every hour the plan picks the cheapest of five things:

| On the page | In the sensor | What it means |
| --- | --- | --- |
| Follow your house | `self_use` | Stores solar energy you have left and supplies your house, so you use as little from the grid as possible |
| Only store solar energy | `store_solar` | Stores solar energy you have left. Your house uses the grid, so the battery stays full for more expensive hours |
| Rest | `hold` | Does nothing and keeps its energy |
| Charge from the grid | `charge` | Fills the battery with cheap electricity |
| Sell stored energy | `discharge` | Supplies at a fixed power. What your house does not use goes to the grid. Is your battery not able to follow your house? Then this is called **Supply at a fixed power** |

**How your battery is controlled**

Look at your battery under **Settings > Devices** in Home Assistant and choose
what you find there:

| Choose | When your battery has | Follows your house | Power can be turned down |
| --- | --- | --- | --- |
| A list of modes | A list such as Self-use, Charge and Standby | Yes, by itself | No |
| A power you can set | A number in W or kW: plus charges, minus supplies | Yes, with your P1 meter | Yes |
| A charge switch | A switch for charging from the grid | Only when that is set in its own app | No |

Not sure? Take the list of modes if your battery has one. In its self-use mode the
battery goes on by itself, also when Home Assistant is off.

**A list of modes**

- Choose the mode for charging and the mode that follows your house, often called
  self-use. Known names are filled in for you.
- Also choose a mode for resting if there is one. It saves energy for later,
  protects the part you always want to keep, and keeps the battery from emptying
  into your car. Without it, only the lower limit in the battery itself protects
  that part. The same goes without a level sensor.
- No mode that follows your house? Then the mode for supplying is the only way
  to use the battery, so selling cannot be turned off.

**A power you can set**

- Turn on **Follow your house**. The power is then adjusted every few seconds
  with your P1 meter.
- First check that your battery is made for frequent changes. Some store every
  new value in memory that wears out. In our simulations a quiet house takes about
  fifteen commands an hour, and a restless one up to about 200. When an induction
  hob or passing clouds keep changing the reading, the battery leaves the peaks to
  the grid, because it is always a moment late.
- If Home Assistant fails suddenly, the battery keeps its last power until it is
  told otherwise. So take a battery that has a time limit on its power setting,
  or prefer the list of modes.
- After every start of Home Assistant there is a check whether plus charges and
  minus supplies. The battery then rests for about a minute, a few times. Until
  that is sure it follows or sells with 1000 W at most. In our simulations this
  took a quarter of an hour in a quiet house and about 25 minutes on a normal
  evening. Another P1 sensor starts a new check.
- Does the battery do the opposite of what is asked? Then it stays at 0 W and the
  page tells you. **Control the battery the other way around** solves it for a
  battery that charges with minus and supplies with plus. Did you change it in the
  app of your battery? Then press **Check again**. With **Follow your house** on it
  is also checked again by itself after an hour, two hours and so on.
- Do you leave **Follow your house** off? Then this is only found with a power
  sensor of your battery that reports at least every 30 seconds, and with a
  battery that reacts within a minute. Otherwise nothing checks it. So watch your
  P1 meter the first time the battery charges: your use from the grid has to go up.
- The check can only go wrong when something else in your house changes at the
  same moments. With a battery power sensor that is found by itself, and checked
  again. Without that sensor it is only found after a restart of Home Assistant.
- Choose a solar sensor that updates at least every 20 seconds and only measures
  the panels, not the output of an inverter that the battery is connected to as
  well. Then a cloud does not get in the way of the check.
- When the P1 reading is more than 45 seconds old, the battery goes to 0 W. A
  P1MeterKit or WaterP1MeterKit is read at its source. A sensor of another brand
  has to report at least every 30 seconds, also when its value stays the same.
  Every 10 seconds is better.
- A number in percent or ampere cannot follow your house. The battery then
  charges or supplies at full power, or rests. With selling turned off it hardly
  does anything.

**When your battery and its power sensor contradict each other**

One says charging and the other says supplying. Then your P1 meter finds out by
itself which one is right, because everything your battery charges comes from the
grid. It has to see the same thing twice, so a kettle does not fool it. A battery
with a power number rests for about a minute a few times for this. With a list of
modes or a switch it waits until the plan changes something. A sensor that is only
late gets a minute and a half after a command before the page says anything.

- Is the sensor wrong? Then the page shows the button **Read the sensor the other
  way around**.
- Is it the battery with a power number? Then it stays at 0 W, as told above.
- Is it a battery with a list of modes or a switch? Then charging from the grid
  and selling stop. The page asks you to choose the right ones and press **Save**.
- Does the page keep saying that nobody knows who is right? Then look in the app of
  your battery whether it does what the plan wants. The page tells what to do next.

**A charge switch**

- The switch only turns charging from the grid on and off. Choose self-use in the
  app of your battery for the rest of the time.
- It stops a little below the level you set, and starts again when there is room
  for at least ten minutes of charging.

**When the battery waits**

Your main fuse always comes first:

- Charging from the grid only starts when your main fuse has room for it. With a
  list of modes or a charge switch that is the full power, because it cannot be
  turned down. All of it is counted on your busiest phase, also when your battery
  uses three. So on 3x25 A, a battery of 5.5 kW or more does not charge from the
  grid that way.
- Selling is checked too, so your solar panels and your battery together do not
  overload the fuse. This needs a P1 meter that gives the power of every phase,
  or a home with one phase. When the P1 meter is gone, selling waits.
- While your battery charges from the grid or sells, your main fuse is checked
  every few seconds. Do you turn on the oven, or does your car start? Then the
  battery gets less power or stops, usually within a minute. That is fast enough
  for a main fuse, which can carry a bit too much for a while.
- Did your car or an appliance just start? Then the battery first keeps that
  power free. An appliance in Smart Loads without a power sensor keeps its full
  power reserved as long as it is on, so choose a sensor if it has one.
- Did your battery charge faster than you filled in? Then the higher power counts
  for a day and the page tells you.
- An old meter that gives no phase currents cannot watch the main fuse. The
  battery then supplies your house and stores solar energy, but only charges from
  the grid after you turn off **Check your grid connection live**. Until then the
  plan does not count on cheap electricity from the grid either.
- A P1 meter of another brand does not tell how busy your main fuse is either.
  The page then asks you to fill in **Take at most from the grid**, and your
  battery stays below that. For a main fuse of 25 A that is 5750 W, for 35 A it is
  8050 W. With three phases you can fill in the same number, to be safe.
- Do you have two P1 meters of SmartHomeShop.io? Then the first one is used, until
  you choose the other one under **Energy > Settings**.
- The battery is not used to charge your car. With a charge switch, or a list
  without a mode for resting, your car waits while the battery supplies power,
  unless you allow home battery support for that car.

Charging and selling also stop when Home Assistant shuts down normally or when
you turn Smart Energy off: a power number goes to 0 W, a charge switch goes off,
and a list goes back to self-use, or to rest when it has no self-use mode.

**What your house uses**

The plan reads the hourly history Home Assistant already has of your P1 meter,
solar panels and battery. So it often knows your house on the first day. Without
history it starts with an average home and learns from there. Smart EV and Smart
Loads plan with the same numbers.

Is something not measured, such as your car, your solar panels or your battery?
Then your house cannot be told apart from it, the history is not used, and the
page tells you which sensor to choose.

**Fixed contracts**

The price is the same all day, so a battery that can follow your house simply
does that. For a battery that cannot, there is little to gain. With a day and a
night price the plan uses the average, because it does not know when the night
price starts at your address.

**Your own automations**

The **Recommendation** sensor keeps saying `hold`, `charge` and `discharge` until
you turn on following your house. After that your automation has to know `self_use`
and `store_solar` as well. **Discharge recommended** then only turns on to supply
at a fixed power, which is mostly selling, and the **Target power** sensor tells
how much. **Self-use recommended** tells that the battery should follow your house.

The advice of this moment can also be applied from an automation:

```yaml
action: smarthomeshop.apply_battery_recommendation
data: {}
```

Repeat it every 5 minutes. Much faster than that gives the check of a new command
too little time. When the last one is more than 12 minutes ago, your battery stops
following your house with a power number. It also stops charging or selling as soon
as the plan no longer asks for that. So your battery never keeps running on an old
plan.

You can also name what the battery has to do, for example `action: charge` under
`data`. Charging, selling and resting then go on until something else is sent, also
after those 12 minutes. So let your automation end it as well, for example with
`action: self_use` or `action: hold`. Your main fuse is still watched all the time.

**Did you already use the planner?** Then this is different from before:

- With a charge switch on automatic, the sensor says `self_use` whenever no
  charging from the grid is needed. It used to say `hold` or `discharge`. The
  switch itself still only charges from the grid.
- **Charge from the grid up to** is now a real limit. Set it to 100% if the
  battery may be filled completely with cheap electricity.
- Automatic now also works on a fixed contract. A battery that was on automatic
  without doing anything there starts to be controlled.
- A power number in kW now gets kW. It used to get watts. A number in percent or
  ampere is only used at full power, and stays at zero when your main fuse cannot
  carry that.
- Your main fuse now has to have room for the full power of a charge switch or a
  list of modes, so charging may start later.
- Your own use is only learned when the power sensor of your battery is chosen.
- Smart Loads keeps room on your main connection for what your battery supplies
  to your house, because that comes back on the grid when the battery is empty.
  So an appliance may start later.
- **Shadow mode** is now called **Practice run**, also for your car and your
  appliances. For your battery it now also makes its own automation, so the
  logbook shows by itself what would be sent. Was it already on? Then press
  **Save** once in the settings of your battery.
- The capacity has to be between 0.5 and 500 kWh, and both powers between 100 and
  100,000 W. Did you fill in kilowatts, such as 5? Then change it to 5000.

### Built to be safe

- Everything starts in **Advice only** and never touches your hardware. A
  **Practice run** shows in the logbook what would be sent. For your battery it
  does not look at how the battery is controlled, so it may also show rest,
  selling or a lower power that a charge switch or a list of modes does not have.
- The live check of your P1 meter and main fuse is on from the start. Every
  command is checked against a fresh reading right before it is sent. A missing or
  old reading stops a command instead of guessing.
- The battery, Smart EV and Smart Loads share one control lock and one power
  budget, so they never fight over a device or promise the same room twice.
- Smart EV and Smart Loads only stop what they started themselves. A charger
  or appliance you start by hand is never taken over.
- A logbook explains every advice, limit and command. All learning data stays in
  Home Assistant.

Set the right number of phases for your main connection and your car before
using automatic mode: a wrong phase count makes the fuse calculation unsafe.

## Lovelace cards

The cards are added automatically. Find them in the card picker by searching
for **SmartHomeShop**.

| Card | For |
| --- | --- |
| Water, WaterP1 and WaterFlowKit cards | Water usage, flow, leaks and meter readings |
| P1MeterKit card | Live grid power, tariffs and phases |
| UltimateSensor and CeilSense cards | Presence, zones and room climate |
| Live Home card | Live 2D/3D presence for the whole home, one floor or one room |
| Energy cards | Live flow, price outlook, power trend, costs, savings and Smart Energy automations |

Example of the Live Home card in YAML:

```yaml
type: custom:smarthomeshop-home-presence-card
title: Live Home
floor: all        # or a floor number, for example 0
view: 3d          # or 2d
height: 430
```

Use `room_id` instead of `floor` to show a single room. A room that needs
airing shows that under its name; set `show_air_advice: false` to leave it out.

## Updating

Update from the Marketplace (or HACS) and restart Home Assistant. Your rooms,
device links, energy settings and statistics are kept. Release notes are on the
[releases page](https://github.com/smarthomeshop/home-assistant-integration/releases).

### Notes for the release with air advice

- Windows imported from an Apple RoomPlan scan were saved as **Fixed window**.
  As the air advice reads the window type, the first start sets them once to
  windows that open, the way a scan is imported now. Set a window that really
  does not open back to **Fixed window** in the floor plan. **Settings >
  Repairs** names the rooms whose windows changed until you confirm. The room
  storage moves to version 1.3: a copy of the data before it is kept in
  `.storage/smarthomeshop.rooms.backup_1_2`, and an older release can still
  read the new file.

### Notes for 1.17

- The first start upgrades the room storage. A copy of the old data is kept in
  `.storage/smarthomeshop.rooms.backup_1_1`, and 1.16 can still read the new
  file if you need to go back.
- Room Designer and Live Home are now one page: the **Floorplan Designer**.
- A room with one damaged setting is repaired instead of hidden. **Settings >
  Repairs** lists it until you confirm.
- Earlier versions allowed one radar in two rooms. Those rooms now show
  presence as unknown and Repairs tells you which radar it is. Unlink it from
  all but one room in the Floorplan Designer.

### Water and gas

- The Energy sync uses **Water Total Consumption** as the water source. It
  starts at 0 again after a restart of the kit, which Home Assistant handles as
  a new meter cycle. The old `sensor.<device>_water_meter_total_cost` entity is
  left behind as unavailable and can be deleted under **Settings > Devices &
  services > Entities**.
- The **Usage today/this week/this month/this year (CC)** sensors use the water
  device class, so you can pick the unit in their entity settings.
- Without a gas meter, no gas helpers are created. Old **Gas Daily, Weekly,
  Monthly and Yearly (CC)** helpers can be deleted under **Settings > Devices &
  services > Helpers**.

## Support

- [Documentation](https://docs.smarthomeshop.io)
- [Report an issue](https://github.com/smarthomeshop/home-assistant-integration/issues)

## License

Copyright (c) 2025-2026 SmartHomeShop.io.

The integration source code is licensed under the
[GNU Affero General Public License v3.0](https://github.com/smarthomeshop/home-assistant-integration/blob/main/LICENSE). Modified versions and
network-accessible derivatives must remain available under the AGPL.

The SmartHomeShop.io name, logos, product names and brand assets are not
licensed under the AGPL. See [TRADEMARKS.md](https://github.com/smarthomeshop/home-assistant-integration/blob/main/TRADEMARKS.md). A separate
commercial license is available for organizations that want to incorporate
this software without the AGPL obligations; contact info@smarthomeshop.io.
