import rp2
from machine import Pin
from time import sleep_us, ticks_ms

MUX_PINS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
SHIELD_GPIO = 14
TRANS_GPIO = 15

MUX_A = Pin(19, Pin.OUT)
MUX_B = Pin(20, Pin.OUT)
MUX_C = Pin(21, Pin.OUT)
MUX_D = Pin(22, Pin.OUT)
MUX_INH = Pin(18, Pin.OUT)

shield_pin = Pin(SHIELD_GPIO, Pin.OUT, value=0)
trans_pin = Pin(TRANS_GPIO, Pin.OUT, value=0)

@rp2.asm_pio(set_init=rp2.PIO.OUT_LOW, out_init=rp2.PIO.OUT_LOW)
def pio_touch_scan():
    wrap_target()

    set(pindirs, 1)
    pull(block)
    set(x, 7)

    label("main_loop")

    set(pindirs, 1)
    out(pins, 2)
    set(pins, 1) [31]
    set(pindirs, 0) [31]
    out(pins, 2)
    out(y, 1)
    jmp(not_y, "skip_jit")
    nop()
    label("skip_jit")

    mov(y, invert(null))

    label("timer")
    jmp(pin, "still_high")
    jmp("done")
    label("still_high")
    jmp(y_dec, "timer")
    label("done")

    in_(y, 15)
    out(y, 1)
    jmp(y_dec, "no_push")
    push()
    label("no_push")

    jmp(x_dec, "main_loop")
    wrap()


sense_pin = Pin(MUX_PINS[0], Pin.OUT, Pin.PULL_DOWN)

sm = rp2.StateMachine(
    0,
    pio_touch_scan,
    freq=125_000_000,
    set_base=sense_pin,
    out_base=shield_pin,
    jmp_pin=sense_pin,
    out_shiftdir=rp2.PIO.SHIFT_RIGHT,
)

sm.active(1)


def select_mux_channel(channel):
    if not 0 <= channel <= 15:
        raise ValueError("CD4067 channel must be 0-15")

    MUX_A.value(channel & 0b0001)
    MUX_B.value((channel >> 1) & 0b0001)
    MUX_C.value((channel >> 2) & 0b0001)
    MUX_D.value((channel >> 3) & 0b0001)

    sleep_us(2)
    MUX_INH.value(0)


def disable_mux():
    MUX_INH.value(1)


@micropython.native
def get_many_bursts(kick_mode, num_reps):
    start = 1 if kick_mode < 0 else 0
    kick = 1 if kick_mode > 0 else 0

    unit = (kick << 1) | kick

    cmd = 0
    for i in range(4):
        push_flag = 0 if (i % 2 == 1) else 1
        jit = 1 if (i & 2) else 0
        cmd |= ((push_flag << 3) | (jit << 2) | unit) << (i * 4)

    cmd |= cmd << 16

    rsum1 = rsum2 = 0
    loop_reps = int(num_reps / 8)

    for _ in range(loop_reps):
        sm.put(cmd)

        res_sum = 0
        for _ in range(4):
            res = sm.get()
            res_sum += (32767 + (32767 << 15)) - res

        rsum1 += res_sum & 32767
        rsum2 += (res_sum >> 15) & 32767

    return (rsum1 + rsum2) / loop_reps * 16


def read_mux_gpio(gpio, samples=1024):
    if gpio not in MUX_PINS:
        raise ValueError(f"{gpio} not connected to a mux")

    channel = MUX_PINS.index(gpio)
    select_mux_channel(channel)

    sense_pin = Pin(gpio, Pin.OUT, Pin.PULL_DOWN)
    sm.init(
        125_000_000,
        set_base=sense_pin,
        out_base=shield_pin,
        jmp_pin=sense_pin,
        out_shiftdir=rp2.PIO.SHIFT_RIGHT,
    )
    sm.active(1)

    ns_kick_low = get_many_bursts(-1, samples / 2)
    ns_kick_high = get_many_bursts(1, samples)
    ns_kick_low = (ns_kick_low + get_many_bursts(-1, samples / 2)) * 0.5

    return ns_kick_high - ns_kick_low


def read_all_mux_gpios(samples=1024):
    results = {}

    for gpio in MUX_PINS:
        results[gpio] = read_mux_gpio(gpio, samples)

    disable_mux()
    return results


def monitor_touches(samples=1024):
    baselines = None

    while True:
        readings = read_all_mux_gpios(samples)

        if baselines is None:
            baselines = dict(readings)

        for gpio, value in readings.items():
            offset = value - baselines[gpio]
            print(f"GPIO{gpio:2d} value={value:9.2f} offset={offset:8.2f}")

        print()
        sleep_ms(50)

monitor_touches()