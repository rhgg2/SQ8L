// Plays a list of MIDI events on the SQ8L engine of src/engine/. Built and called by compare.py.
#include <algorithm>
#include <cstdint>
#include <vector>

#include "Synth.h"

// events: count rows of sample, status, key and velocity, in order of sample
extern "C" void port_play(int program, const int32_t* events, int count, int samples, float* left, float* right)
{
    sq8l::Synth synth(48000.0f);
    synth.setProgram(program);
    constexpr int block = 256;
    int next = 0;
    for (int start = 0; start < samples; start += block)
    {
        const int length = std::min(block, samples - start);
        std::vector<sq8l::RawMidiEvent> now;
        for (; next < count && events[4 * next] < start + length; ++next)
        {
            sq8l::RawMidiEvent event{};
            event.deltaFrames = events[4 * next] - start;
            for (int i = 0; i < 3; ++i) event.data[i] = uint8_t(events[4 * next + 1 + i]);
            now.push_back(event);
        }
        if (!now.empty()) synth.processEvents(now.data(), int(now.size()));
        synth.process(left + start, right + start, length);
    }
}
