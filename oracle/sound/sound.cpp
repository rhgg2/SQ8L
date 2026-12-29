// The sound half of design/hardware-engine.md at one sample per DOC slot, for reference and not for
// speed. The origin of its constants is in that document. Built and called by sound.py.
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>

namespace
{

// The layout and ports of oracle/firmware/sq80.cpp's log.
struct Write { uint64_t time; uint16_t pc, address; uint8_t port, value, padding[2]; };
enum { docPort = 0, dacPort = 2 };

constexpr double step = 1e-6, pi = 3.14159265358979323846;
constexpr double twoVt = 2 * 0.025865;
// The amplifier opens at the threshold, and below it falls by 80 dB in 0.2 V.
constexpr double threshold = 0.22, knee = 0.0217;

struct Oscillator
{
    uint16_t freq = 0;
    uint8_t volume = 0, page = 0, control = 1, table = 0;
    uint32_t phase = 0;
    bool wasHalted = true;
};

struct OnePole
{
    double gain, state = 0;
    explicit OnePole(double tau) : gain(1 - std::exp(-step / tau)) {}
    double low(double x) { return state += gain * (x - state); }
    double high(double x) { return x - low(x); }
};

struct Voice
{
    double hold = 0, y[4] = {}, s[4] = {};
    uint8_t cutoff = 0, resonance = 0, pan = 128, level = 0;
    OnePole levelVolts{2e-3}, panVolts{4.7e-3}, coupling{3.3e-6 * 7.5e3};
};

// drive is volts at the first filter stage per unit of hold voltage, and is guessed.
struct Settings { double drive, feedbackLimit, oscillationVolts; };

struct Machine
{
    const uint8_t* rom;
    Settings settings;
    Oscillator osc[32];
    Voice voice[8];
    double volume[256];
    OnePole sum[2]{OnePole(5.1e3 * 1e-9), OnePole(5.1e3 * 1e-9)};
    OnePole block[2]{OnePole(47e3 * 0.22e-6), OnePole(47e3 * 0.22e-6)};
    OnePole last[2]{OnePole(47e3 * 100e-12), OnePole(47e3 * 100e-12)};
    double before[2] = {};
    bool latched = false;

    Machine(const uint8_t* wave, Settings s) : rom(wave), settings(s)
    {
        // The Apple IIgs measurement in MAME's es5503.cpp.
        auto conduct = [](double v) { return std::pow(2.77 * std::log1p(std::exp((v - 22.1) / 2.77)), 1.104); };
        volume[0] = 0;
        for (int v = 1; v < 256; ++v)
            volume[v] = conduct(v) * 1.0042 / conduct(255) - 0.0042;
    }

    void apply(const Write& w)
    {
        const int a = w.address & 0xff;
        if (w.port == dacPort)
        {
            Voice& v = voice[a & 7];
            if (!(a & 0x08)) v.cutoff = w.value;
            if (!(a & 0x10)) v.resonance = w.value;
            if (!(a & 0x20)) v.pan = w.value;
            if (!(a & 0x40)) v.level = w.value;
        }
        else if (w.port == docPort && a < 0xe0)
        {
            Oscillator& o = osc[a & 31];
            switch (a >> 5)
            {
                case 0: o.freq = uint16_t((o.freq & 0xff00) | w.value); break;
                case 1: o.freq = uint16_t((o.freq & 0x00ff) | w.value << 8); break;
                case 2: o.volume = w.value; break;
                case 4: o.page = w.value; break;
                case 5: o.control = w.value; break;
                case 6: o.table = w.value; break;
            }
        }
    }

    // One oscillator's slot, after MAME's es5503_device::visit; returns its level and channel.
    double slot(int index, int& channel)
    {
        Oscillator& o = osc[index];
        Oscillator& partner = osc[index ^ 1];
        const int mode = o.control >> 1 & 3, size = o.table >> 3 & 7, resolution = o.table & 7;
        const bool halted = o.control & 1, even = !(index & 1);
        channel = o.control >> 4 & 7;
        // U53 on the board latches the top channel bit, which reaches the wave ROMs a slot late.
        const bool upperRoms = latched;
        latched = o.control & 0x80;
        if (o.wasHalted && (mode & 1)) o.phase = 0;
        o.wasHalted = halted;
        if (halted) return 0;

        const uint32_t top = 1u << (17 + resolution), length = 256u << size;
        const uint32_t base = (uint32_t(o.page) << 8 & ~(length - 1)) | (o.table & 0x40 ? 0x20000 : 0) | (upperRoms ? 0x10000 : 0);
        const uint8_t byte = rom[base + (o.phase >> (9 + resolution - size) & (length - 1))];
        double level = 0;
        if (byte)
        {
            if (mode == 2 && !even)
            {
                if (index < 31 && !(osc[index + 1].control & 1)) osc[index + 1].volume = byte;
            }
            else
                level = (byte - 128) / 128.0 * volume[o.volume];
        }
        o.phase = (o.phase & (top - 1)) + o.freq;
        if (!byte) o.control |= 1;
        else if (o.phase >= top)
        {
            o.phase &= top - 1;
            const bool partnerSwapped = (partner.control & 7) == 7;
            if (mode == 1 && (!even || !partnerSwapped)) o.control |= 1;
            if (mode == 2 && even) o.phase = partner.phase = 0;
            if (mode == 3) o.control |= 1;
        }
        if (even && mode == 3 && (o.control & 1)) partner.control &= 0xfe;
        return level;
    }

    double filter(Voice& v, double held)
    {
        const double millivolts = -91.658 + 0.916587 * v.cutoff;
        const double free = 964.6 * std::exp(millivolts / 28.5);
        const double cutoff = free / (1 + free / 66e3);  // fitted to SQ8L's table at the top
        const double g = pi * cutoff * step;
        const double r = 4 * (v.resonance * 5.0 / 255) / settings.oscillationVolts;
        const double in = (1 + 0.375 * r) * held * settings.drive;
        const double limit = settings.feedbackLimit;
        for (int pass = 0; pass < 5; ++pass)
        {
            double x = in - limit * std::tanh(r * v.y[3] / limit);
            for (int i = 0; i < 4; ++i)
            {
                const double gain = i == 3 ? g * 0.936 : g;
                v.y[i] = v.s[i] + gain * twoVt * std::tanh((x - v.y[i]) / twoVt);
                x = v.y[i];
            }
        }
        for (int i = 0; i < 4; ++i) v.s[i] = 2 * v.y[i] - v.s[i];
        return v.y[3] / settings.drive;
    }

    void run(uint64_t slotIndex, float* out)
    {
        static const double source = 720, input = 4500, cap = 10e-9;
        static const double final = input / (source + input);
        static const double charge = std::exp(-step / (cap * source * final)), drain = std::exp(-step / (cap * input));
        const int position = int(slotIndex % 26);
        int channel = -1;
        const double level = position < 24 ? slot(position, channel) : 0;
        double mix[2] = {};
        for (int i = 0; i < 8; ++i)
        {
            Voice& v = voice[i];
            const double old = v.hold;
            v.hold = i == channel ? level * final + (old - level * final) * charge : old * drain;
            const double filtered = v.coupling.high(filter(v, (old + v.hold) / 2));
            const double volts = v.levelVolts.low(v.level * 5.0 / 255);
            const double amp = knee * std::log1p(std::exp((volts - threshold) / knee)) / (5 - threshold);
            const double right = std::clamp(v.panVolts.low(v.pan * 5.0 / 255) / 5, 0.0, 1.0);
            mix[0] += filtered * amp * (1 - right);
            mix[1] += filtered * amp * right;
        }
        for (int side = 0; side < 2; ++side)
        {
            const double coupled = block[side].high(sum[side].low(mix[side]));
            const double lifted = coupled + (coupled - before[side]) / step * 47e3 * 330e-12;
            before[side] = coupled;
            out[side] = float(last[side].low(lifted));
        }
    }
};

} // namespace

extern "C" void render(const Write* writes, size_t count, const uint8_t* rom, uint64_t first, uint64_t slots,
                       double drive, double feedbackLimit, double oscillationVolts, float* out, float* hold)
{
    Machine machine(rom, {drive, feedbackLimit, oscillationVolts});
    size_t next = 0;
    for (uint64_t i = 0; i < slots; ++i)
    {
        for (; next < count && writes[next].time <= (first + i) * 8; ++next) machine.apply(writes[next]);
        machine.run(first + i, out + 2 * i);
        hold[i] = float(machine.voice[0].hold);
    }
}
