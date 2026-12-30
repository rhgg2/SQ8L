// The digital half of an SQ-80, which runs the OS ROM and logs its accesses to the sound hardware.
// Writes to a range of memory can be logged too.
//
// Time is in cycles of the 8 MHz master clock. Built and called by firmware.py.
#include <cstring>
#include <vector>

#include "cpu6809.h"
#include "duart2681.h"

namespace
{

// A CPU cycle is half of a DOC slot.
constexpr uint64_t cycleTime = 4;

enum Port : uint8_t { docWrite, docRead, dacWrite, midiOut, panelOut, diskWrite, diskRead, unmapped, memoryWrite };

// One access: its time is the end of the bus cycle, and pc is the instruction which made it.
struct Access
{
    uint64_t time;
    uint16_t pc;
    uint16_t address;
    uint8_t port;
    uint8_t value;
    uint8_t padding[2];
};

class Machine
{
public:
    Machine(const uint8_t* low, const uint8_t* high) : cpu(*this)
    {
        std::memcpy(romLow, low, sizeof romLow);
        std::memcpy(romHigh, high, sizeof romHigh);
        cpu.reset();
    }

    // ---- the CPU's bus ----

    uint8_t read(uint16_t address)
    {
        passCycle(isDoc(address));
        if (address >= 0x8000)
            return romHigh[address - 0x8000];
        if (address >= 0x7000)
            return romLow[bank() * 0x1000 + (address - 0x7000)];
        if (address < 0x2000)
            return ram[address];
        if (address >= 0x4000 && address < 0x6000)
            return sequencerByte(address);
        if (isDoc(address))
        {
            const uint8_t value = readDoc(uint8_t(address));
            record(docRead, address & 0xff, value);
            return value;
        }
        if (address >= 0x6400 && address < 0x6800)
            return duart.read(address & 15, clock);
        if (address >= 0x6e00 && address < 0x7000)
        {
            record(diskRead, address & 3, diskStatus);
            return diskStatus;
        }
        record(unmapped, address, 0xff);
        return 0xff;
    }

    void write(uint16_t address, uint8_t value)
    {
        passCycle(isDoc(address));
        if (address >= watchStart && address < watchEnd)
            record(memoryWrite, address, value);
        if (address < 0x2000)
            ram[address] = value;
        else if (address >= 0x4000 && address < 0x6000)
            sequencerByte(address) = value;
        else if (isDoc(address))
        {
            doc[address & 0xff] = value;
            record(docWrite, address & 0xff, value);
        }
        else if (address >= 0x6400 && address < 0x6800)
            duart.write(address & 15, value, clock);
        else if (address >= 0x6800 && address < 0x6c00)
            record(dacWrite, address & 0xff, value);
        else if (address >= 0x6c00 && address < 0x6e00)
            dosRamSelected = value & 1;
        else if (address >= 0x6e00 && address < 0x7000)
            record(diskWrite, address & 3, value);
        else
            record(unmapped, address, value);
    }

    void idle() { passCycle(false); }

    // ---- control ----

    // Runs until the clock reaches the given time; returns false on an undefined opcode.
    bool runUntil(uint64_t end)
    {
        while (clock < end && !cpu.illegal)
            cpu.step();
        return !cpu.illegal;
    }

    // Runs until the instruction at an address has been executed; returns false if that is not by the given time.
    bool runPast(uint16_t address, uint64_t end)
    {
        while (clock < end && !cpu.illegal)
        {
            cpu.step();
            if (cpu.instruction == address)
                return true;
        }
        return false;
    }

    Cpu6809<Machine> cpu;
    Duart2681 duart;
    std::vector<Access> log;
    uint64_t clock = 0;
    uint8_t ram[0x2000] = {};
    // The DOC's converter reads one of eight controls, selected by the ROM bank lines.
    uint8_t controls[8] = {};
    uint16_t watchStart = 0, watchEnd = 0;

private:
    uint8_t romLow[0x8000];
    uint8_t romHigh[0x8000];
    uint8_t dosRam[0x2000] = {};
    uint8_t sequencerRam[0x10000] = {};
    uint8_t doc[0x100] = {};
    bool dosRamSelected = true;
    static constexpr uint8_t diskStatus = 0;

    static bool isDoc(uint16_t address) { return address >= 0x6000 && address < 0x6400; }

    int bank() const { return duart.outputPins() >> 1 & 7; }

    // The DOC serves the CPU in the second half of its slot, and the board stretches a cycle to meet it.
    void passCycle(bool forDoc)
    {
        clock += cycleTime;
        if (forDoc && clock % (2 * cycleTime) != 0)
            clock += cycleTime;
        duart.advance(clock);
        cpu.irqLine = cpu.firqLine = duart.interrupting();
        for (int i = 0; i < 2; ++i)
        {
            auto& sent = duart.channels[i].sent;
            for (; !sent.empty(); sent.pop_front())
                log.push_back({sent.front().start, 0, 0, i ? panelOut : midiOut, sent.front().value, {}});
        }
    }

    void record(Port port, uint16_t address, uint8_t value)
    {
        log.push_back({clock, cpu.instruction, address, port, value, {}});
    }

    uint8_t& sequencerByte(uint16_t address)
    {
        const uint16_t offset = uint16_t(address - 0x4000);
        if (dosRamSelected)
            return dosRam[offset];
        return sequencerRam[(bank() >> 2) * 0x8000 + (bank() & 3) * 0x2000 + offset];
    }

    // Oscillators do not run here, so none is ever seen to end or to interrupt.
    uint8_t readDoc(uint8_t address) const
    {
        if (address == 0xe0)
            return 0xff;
        if (address == 0xe2)
            return controls[bank()];
        return doc[address];
    }
};

struct FlatMemory
{
    uint8_t* bytes;
    uint64_t cycles = 0;

    uint8_t read(uint16_t address) { ++cycles; return bytes[address]; }
    void write(uint16_t address, uint8_t value) { ++cycles; bytes[address] = value; }
    void idle() { ++cycles; }
};

} // namespace

extern "C"
{

Machine* sq80_new(const uint8_t* low, const uint8_t* high) { return new Machine(low, high); }
void sq80_free(Machine* m) { delete m; }
bool sq80_run_until(Machine* m, uint64_t end) { return m->runUntil(end); }
bool sq80_run_past(Machine* m, uint16_t address, uint64_t end) { return m->runPast(address, end); }
uint64_t sq80_clock(const Machine* m) { return m->clock; }
uint16_t sq80_instruction(const Machine* m) { return m->cpu.instruction; }
uint8_t* sq80_ram(Machine* m) { return m->ram; }
uint8_t* sq80_controls(Machine* m) { return m->controls; }
void sq80_set_input_pins(Machine* m, uint8_t pins) { m->duart.inputPins = pins; }
void sq80_watch(Machine* m, uint16_t start, uint16_t end) { m->watchStart = start; m->watchEnd = end; }
size_t sq80_log_length(const Machine* m) { return m->log.size(); }
const Access* sq80_log(const Machine* m) { return m->log.data(); }

// Puts a byte on the wire of channel 0 (MIDI) or 1 (keyboard processor), no earlier than the given time.
void sq80_send(Machine* m, int channel, uint64_t time, uint8_t value)
{
    m->duart.channels[channel].line.push_back({time, value});
}

// Executes one instruction over 64 KB of plain memory; returns its cycles, or 0 if it is undefined.
uint64_t cpu6809_step(uint8_t* memory, Cpu6809<FlatMemory>::Registers* registers)
{
    FlatMemory bus{memory};
    Cpu6809<FlatMemory> cpu(bus);
    cpu.r = *registers;
    cpu.step();
    *registers = cpu.r;
    return cpu.illegal ? 0 : bus.cycles;
}

}
