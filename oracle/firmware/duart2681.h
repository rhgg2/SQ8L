// The 2681 serial chip as the SQ-80 uses it: channel A is MIDI, channel B is the keyboard processor.
//
// Time is in cycles of the 8 MHz master clock. Baud rates are fixed by the board's input pins, so
// the clock select registers are ignored.
#pragma once

#include <cstdint>
#include <deque>

class Duart2681
{
public:
    struct Arrival
    {
        uint64_t start;
        uint8_t value;
    };

    struct Channel
    {
        uint64_t byteTime = 0;
        std::deque<Arrival> line;
        std::deque<uint8_t> received;
        uint64_t receiverFree = 0;
        bool receiving = false, transmitting = false;
        bool holding = false, shifting = false;
        uint8_t held = 0, shifted = 0;
        uint64_t shiftEnd = 0;
        uint8_t mode[2] = {0, 0};
        int modeIndex = 0;
        bool overrun = false;
        // Bytes which have finished leaving, for the machine to collect.
        std::deque<Arrival> sent;
    };

    Channel channels[2];
    uint8_t inputPins = 0x7f;

    Duart2681()
    {
        channels[0].byteTime = 10 * 8000000 / 31250;
        channels[1].byteTime = 10 * 8000000 / 62500;
    }

    uint8_t outputPins() const { return uint8_t(~outputRegister); }

    bool interrupting() const { return status() & interruptMask; }

    void advance(uint64_t now)
    {
        for (Channel& channel : channels)
        {
            while (!channel.line.empty())
            {
                const Arrival next = channel.line.front();
                const uint64_t start = next.start > channel.receiverFree ? next.start : channel.receiverFree;
                if (start + channel.byteTime > now)
                    break;
                channel.receiverFree = start + channel.byteTime;
                channel.line.pop_front();
                if (!channel.receiving)
                    continue;
                if (channel.received.size() < 3)
                    channel.received.push_back(next.value);
                else
                    channel.overrun = true;
            }
            if (channel.shifting && channel.shiftEnd <= now)
            {
                channel.shifting = false;
                channel.sent.push_back({channel.shiftEnd, channel.shifted});
            }
            if (channel.holding && !channel.shifting)
            {
                channel.holding = false;
                channel.shifting = true;
                channel.shifted = channel.held;
                channel.shiftEnd = now + channel.byteTime;
            }
        }
        while (counting && now >= counterEnd)
        {
            counterReady = true;
            counterEnd += timerMode() ? timerPeriod() : 0x10000 * countTime();
        }
    }

    uint8_t read(int address, uint64_t now)
    {
        Channel& channel = channels[address >> 3 & 1];
        switch (address & 15)
        {
        case 0x0:
        case 0x8:
        {
            const uint8_t value = channel.mode[channel.modeIndex];
            channel.modeIndex = 1;
            return value;
        }
        case 0x1:
        case 0x9: return channelStatus(channel);
        case 0x3:
        case 0xb:
        {
            if (channel.received.empty())
                return 0;
            const uint8_t value = channel.received.front();
            channel.received.pop_front();
            return value;
        }
        case 0x4: return uint8_t(inputPins & 0x0f);
        case 0x5: return status();
        case 0x6: return uint8_t(count(now) >> 8);
        case 0x7: return uint8_t(count(now));
        case 0xd: return uint8_t(inputPins | 0x80);
        case 0xe:
            counting = countTime() != 0;
            counterEnd = now + (timerMode() ? timerPeriod() : preset * countTime());
            return 0xff;
        case 0xf:
            counterReady = false;
            counting = counting && timerMode();
            return 0xff;
        default: return 0xff;
        }
    }

    void write(int address, uint8_t value, uint64_t now)
    {
        Channel& channel = channels[address >> 3 & 1];
        switch (address & 15)
        {
        case 0x0:
        case 0x8:
            channel.mode[channel.modeIndex] = value;
            channel.modeIndex = 1;
            break;
        case 0x2:
        case 0xa: command(channel, value); break;
        case 0x3:
        case 0xb:
            if (channel.transmitting)
            {
                channel.held = value;
                channel.holding = true;
            }
            break;
        case 0x4:
            auxiliary = value;
            if (timerMode() && !counting && countTime())
            {
                counting = true;
                counterEnd = now + timerPeriod();
            }
            break;
        case 0x5: interruptMask = value; break;
        case 0x6: preset = uint16_t((preset & 0x00ff) | value << 8); break;
        case 0x7: preset = uint16_t((preset & 0xff00) | value); break;
        case 0xe: outputRegister |= value; break;
        case 0xf: outputRegister &= uint8_t(~value); break;
        }
    }

private:
    uint8_t auxiliary = 0;
    uint8_t interruptMask = 0;
    uint8_t outputRegister = 0;
    uint16_t preset = 0;
    bool counting = false, counterReady = false;
    uint64_t counterEnd = 0;

    bool timerMode() const { return auxiliary & 0x40; }

    // Master clocks per count, or 0 for the external sources, which the board does not wire.
    uint64_t countTime() const
    {
        switch (auxiliary >> 4 & 7)
        {
        case 3:
        case 7: return 32;
        case 6: return 2;
        default: return 0;
        }
    }

    // The timer is a square wave which changes over at each count of the preset.
    uint64_t timerPeriod() const { return 2 * uint64_t(preset ? preset : 0x10000) * countTime(); }

    uint16_t count(uint64_t now) const
    {
        return counting ? uint16_t((counterEnd - now) / countTime()) : preset;
    }

    static uint8_t channelStatus(const Channel& channel)
    {
        const bool ready = channel.transmitting && !channel.holding;
        return uint8_t(!channel.received.empty() | (channel.received.size() >= 3) << 1 | ready << 2 |
                       (ready && !channel.shifting) << 3 | channel.overrun << 4);
    }

    uint8_t status() const
    {
        uint8_t bits = uint8_t(counterReady << 3);
        for (int i = 0; i < 2; ++i)
        {
            const Channel& channel = channels[i];
            const size_t wanted = channel.mode[0] & 0x40 ? 3 : 1;
            bits |= uint8_t((channel.transmitting && !channel.holding) << (4 * i));
            bits |= uint8_t((channel.received.size() >= wanted) << (4 * i + 1));
        }
        return bits;
    }

    static void command(Channel& channel, uint8_t value)
    {
        switch (value >> 4 & 7)
        {
        case 1: channel.modeIndex = 0; break;
        case 2:
            channel.receiving = false;
            channel.received.clear();
            break;
        case 3: channel.transmitting = channel.holding = false; break;
        case 4: channel.overrun = false; break;
        }
        if (value & 1) channel.receiving = true;
        if (value & 2) channel.receiving = false;
        if (value & 4) channel.transmitting = true;
        if (value & 8) channel.transmitting = false;
    }
};
