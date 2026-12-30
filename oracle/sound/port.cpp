// Plays a list of MIDI events on the SQ8L engine of src/engine/, and compares its programs with the SQ-80's.
// Built by compare.py.
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <iterator>
#include <vector>

#include "Synth.h"
#include "SysEx.h"

// events: count rows of sample, status, key and velocity, in order of sample
// levels: the greatest amplifier level of any voice, 0 to 255, at the end of each block
// cutoffs: the filter cutoff of that voice, 0 to 255
extern "C" void port_play(int program, const int32_t* events, int count, int samples, int block, float* left,
                          float* right, int32_t* levels, int32_t* cutoffs)
{
    sq8l::Synth synth(48000.0f);
    synth.setProgram(program);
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
        const auto& amps = synth.modules().amp;
        const auto loudest = std::max_element(std::begin(amps), std::end(amps), [](const auto& a, const auto& b) {
            return a.level < b.level;
        });
        levels[start / block] = loudest->level;
        cutoffs[start / block] = synth.master().filter(int(loudest - std::begin(amps)), 0).cutoff;
    }
}

// Whether the 102 bytes of an SQ-80 program convert, as SQ8L converts its factory bank, to the program at index.
extern "C" bool port_is_program(int index, const uint8_t* raw)
{
    sq8l::Synth synth(48000.0f);
    synth.setProgram(index);
    sq8l::Program converted;
    sq8l::sysex::programFromSq80Bytes(raw, converted, 1, 0, 4, -12);
    return !std::memcmp(converted.bytes, synth.editBuffer().current().bytes, sizeof converted.bytes);
}
