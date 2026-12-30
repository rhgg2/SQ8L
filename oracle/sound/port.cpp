// Plays a list of MIDI events on the SQ8L engine of src/engine/, and converts programs of the SQ-80 to its own.
// Built by compare.py.
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <iterator>
#include <vector>

#include "Synth.h"
#include "SysEx.h"

// program: the 540 bytes of an SQ8L program
// events: count rows of sample, status, key and velocity, in order of sample
// levels: the greatest amplifier level of any voice, 0 to 255, at the end of each block
// cutoffs: the filter cutoff of that voice, 0 to 255
// volumes: rows of the volumes of its three oscillators, 0 to 127 with 8 fractional bits
// lfos: rows of the outputs of its first three LFOs
// frequencies: rows of the DOC frequencies of its three oscillators
// pans: its pan, -63 to 63
extern "C" void port_play(const uint8_t* program, const int32_t* events, int count, int samples, int block,
                          float* left, float* right, int32_t* levels, int32_t* cutoffs, int32_t* volumes,
                          int32_t* lfos, int32_t* frequencies, int32_t* pans)
{
    sq8l::Synth synth(48000.0f);
    std::memcpy(synth.editBuffer().current().bytes, program, sq8l::kProgramSize);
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
        const int voice = int(loudest - std::begin(amps));
        cutoffs[start / block] = synth.master().filter(voice, 0).cutoff;
        pans[start / block] = loudest->pan;
        for (int i = 0; i < 3; ++i)
        {
            frequencies[3 * (start / block) + i] = int32_t(synth.modules().doc.voice[voice].osc[i].freq);
            volumes[3 * (start / block) + i] = synth.modules().docVoiceParams(voice).osc[i].level;
            lfos[3 * (start / block) + i] = synth.modules().lfo[voice][i].output;
        }
    }
}

extern "C" void port_factory_program(int index, uint8_t* program)
{
    sq8l::Synth synth(48000.0f);
    synth.setProgram(index);
    std::memcpy(program, synth.editBuffer().current().bytes, sq8l::kProgramSize);
}

// Converts the 102 bytes of an SQ-80 program as SQ8L converted its factory bank.
extern "C" void port_convert(const uint8_t* raw, uint8_t* program)
{
    sq8l::Program converted;
    sq8l::sysex::programFromSq80Bytes(raw, converted, 1, 0, 4, -12);
    std::memcpy(program, converted.bytes, sq8l::kProgramSize);
}
