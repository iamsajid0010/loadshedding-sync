# Hardware node – wiring and safety (ESP8266)

> ## ⚠️ SAFETY FIRST
> * **Never connect any ESP8266 pin to mains (220 V AC).** Not directly, not through a resistor.
> * Detect mains only through **(A) a certified 5 V USB phone adapter** (its 5 V output is isolated from the mains), or **(B) a ready-made, isolated ZMPT101B voltage module**.
> * Use only certified adapters. Do not open or modify an adapter. Keep all mains wiring inside someone else's certified products (adapter, power strip).
> * If you are not experienced with mains electricity, use option A only: plug the adapter into the socket and touch nothing inside.
> * A node is optional. The app works with crowd reports alone.

## Bill of materials (about 600–900 BDT)
| Part | Why |
|---|---|
| NodeMCU or Wemos D1 mini (ESP8266) | Wi-Fi microcontroller |
| Certified 5 V USB phone adapter (plugged into the mains socket) | Isolated "mains present" signal |
| Small power bank or 18650 cell + charger/boost board (with pass-through) | Keeps the node alive for the "last gasp" packet |
| 2 resistors, 10 kΩ + 20 kΩ (voltage divider) | Brings 5 V down to 3.3 V logic |
| *Optional* ZMPT101B isolated AC voltage module | Low-voltage (brownout) detection |

## Option A – "mains present" from the phone adapter
```
 mains socket ──► [certified 5V USB adapter] ──► 5V ──► 20kΩ ──┬── D5 (GPIO14)
                                                                 │
                                                               10kΩ
                                                                 │
                                                                GND (shared with the ESP8266)
```
* 5 V × 10/(10+20) = 1.67 V. That is above the ESP8266 logic-high threshold (about 1.65 V), but marginal.
  For a safer margin use 10 kΩ over 15 kΩ (5 V → 2.0 V) – it is still below 3.3 V.
* When mains is lost the adapter output drops to 0 V, D5 reads LOW, and the sketch sends `mains_lost`.
* The ESP8266 itself is powered from the **power bank** (not from the adapter you sense), so it stays on during the outage.

## Option B – voltage with a ZMPT101B module (optional)
* Module VCC → 3.3 V (check your module's rating; many accept 5 V and then need a divider on the output), GND → GND, OUT → A0.
* The mains side of the module is isolated by its transformer. Keep that side enclosed and away from the low-voltage side.
* Set `USE_ZMPT = true` in the sketch and calibrate `ZMPT_CALIBRATION` against a trusted multimeter.
* The server marks readings between 50 V and 180 V as **low voltage**.

## Register the node
1. Log in as admin → **Admin → Devices** → add a device with its area. The API key is shown **once**.
2. Paste it into `DEVICE_API_KEY` in `esp8266_node.ino`, along with Wi-Fi and the server URL.
3. Flash with the Arduino IDE, open the Serial Monitor at 115200 baud, and unplug the adapter to test: you should see `mains LOST` and `mains_lost -> 200`.

## What the server does with it
| Packet | Meaning |
|---|---|
| `heartbeat` with `mains_ok:true` | Node alive, power present |
| `mains_lost` | Explicit outage from backup power (strong evidence) |
| No packet for 3 × interval | **Silent** – ambiguous (Wi-Fi/ISP may be down); it is **not** counted as an outage |
