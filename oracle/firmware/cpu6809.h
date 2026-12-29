// A Motorola 6809 which performs each bus cycle of an instruction in order, one call per cycle.
//
// Bus supplies read(address), write(address, value) and idle(), each lasting one cycle.
#pragma once

#include <cstdint>

template <class Bus>
class Cpu6809
{
public:
    enum Flag : uint8_t { C = 1, V = 2, Z = 4, N = 8, I = 16, H = 32, F = 64, E = 128 };

    struct Registers
    {
        uint8_t a = 0, b = 0, dp = 0, cc = I | F;
        uint16_t x = 0, y = 0, u = 0, s = 0, pc = 0;
    };

    Registers r;
    bool irqLine = false;
    bool firqLine = false;
    // The address of the instruction in progress, or of the last one.
    uint16_t instruction = 0;
    // Set by an opcode which the 6809 does not define; the program counter stays on it.
    bool illegal = false;

    explicit Cpu6809(Bus& b) : bus(b) {}

    void reset()
    {
        r = Registers();
        waiting = Waiting::no;
        illegal = false;
        nmiPending = false;
        r.pc = readWord(0xfffe);
    }

    void nmi() { nmiPending = true; }

    // Executes one instruction or interrupt entry, or one cycle of waiting for an interrupt.
    void step()
    {
        if (interrupted())
            return;
        if (waiting != Waiting::no)
        {
            bus.idle();
            return;
        }
        instruction = r.pc;
        execute(fetch());
        if (illegal)
            r.pc = instruction;
    }

private:
    enum class Waiting { no, sync, stacked };

    Bus& bus;
    Waiting waiting = Waiting::no;
    bool nmiPending = false;

    // ---- bus ----

    void idle(int cycles = 1)
    {
        while (cycles-- > 0)
            bus.idle();
    }

    uint8_t fetch() { return bus.read(r.pc++); }

    uint16_t fetchWord()
    {
        const uint8_t high = fetch();
        return uint16_t(high << 8 | fetch());
    }

    uint16_t readWord(uint16_t address)
    {
        const uint8_t high = bus.read(address);
        return uint16_t(high << 8 | bus.read(uint16_t(address + 1)));
    }

    void writeWord(uint16_t address, uint16_t value)
    {
        bus.write(address, uint8_t(value >> 8));
        bus.write(uint16_t(address + 1), uint8_t(value));
    }

    void push(uint16_t& stack, uint8_t value) { bus.write(--stack, value); }

    void pushWord(uint16_t& stack, uint16_t value)
    {
        push(stack, uint8_t(value));
        push(stack, uint8_t(value >> 8));
    }

    uint8_t pull(uint16_t& stack) { return bus.read(stack++); }

    uint16_t pullWord(uint16_t& stack)
    {
        const uint8_t high = pull(stack);
        return uint16_t(high << 8 | pull(stack));
    }

    // ---- flags ----

    void flag(uint8_t mask, bool on) { r.cc = uint8_t(on ? r.cc | mask : r.cc & ~mask); }
    bool has(uint8_t mask) const { return r.cc & mask; }

    void signs(uint8_t value)
    {
        flag(N, value & 0x80);
        flag(Z, value == 0);
    }

    void signsWord(uint16_t value)
    {
        flag(N, value & 0x8000);
        flag(Z, value == 0);
    }

    uint16_t d() const { return uint16_t(r.a << 8 | r.b); }

    void setD(uint16_t value)
    {
        r.a = uint8_t(value >> 8);
        r.b = uint8_t(value);
    }

    // ---- interrupts ----

    void pushAll()
    {
        flag(E, true);
        pushWord(r.s, r.pc);
        pushWord(r.s, r.u);
        pushWord(r.s, r.y);
        pushWord(r.s, r.x);
        push(r.s, r.dp);
        push(r.s, r.b);
        push(r.s, r.a);
        push(r.s, r.cc);
    }

    void vector(uint16_t address, uint8_t masks)
    {
        flag(masks, true);
        idle();
        r.pc = readWord(address);
        idle();
    }

    bool interrupted()
    {
        const bool firq = firqLine && !has(F);
        const bool irq = irqLine && !has(I);
        if (waiting == Waiting::sync && (nmiPending || firqLine || irqLine))
            waiting = Waiting::no;
        if (!nmiPending && !firq && !irq)
            return false;

        const bool stacked = waiting == Waiting::stacked;
        waiting = Waiting::no;
        if (!stacked)
        {
            idle(3);
            if (nmiPending || !firq)
                pushAll();
            else
            {
                flag(E, false);
                pushWord(r.s, r.pc);
                push(r.s, r.cc);
            }
        }
        if (nmiPending)
        {
            nmiPending = false;
            vector(0xfffc, I | F);
        }
        else if (firq)
            vector(0xfff6, I | F);
        else
            vector(0xfff8, I);
        return true;
    }

    void softwareInterrupt(uint16_t address, uint8_t masks)
    {
        idle(2);
        pushAll();
        vector(address, masks);
    }

    // ---- addressing ----

    uint16_t direct()
    {
        const uint16_t address = uint16_t(r.dp << 8 | fetch());
        idle();
        return address;
    }

    uint16_t extended()
    {
        const uint16_t address = fetchWord();
        idle();
        return address;
    }

    uint16_t indexed()
    {
        const uint8_t post = fetch();
        uint16_t* const bases[4] = {&r.x, &r.y, &r.u, &r.s};
        uint16_t& base = *bases[post >> 5 & 3];
        if (!(post & 0x80))
        {
            idle(2);
            return uint16_t(base + ((post & 0x1f) ^ 0x10) - 0x10);
        }

        uint16_t address = 0;
        switch (post & 0x0f)
        {
        case 0x0: address = base++; idle(3); break;
        case 0x1: address = base; base = uint16_t(base + 2); idle(4); break;
        case 0x2: address = --base; idle(3); break;
        case 0x3: address = base = uint16_t(base - 2); idle(4); break;
        case 0x4: address = base; idle(1); break;
        case 0x5: address = uint16_t(base + int8_t(r.b)); idle(2); break;
        case 0x6: address = uint16_t(base + int8_t(r.a)); idle(2); break;
        case 0x8: address = uint16_t(base + int8_t(fetch())); idle(1); break;
        case 0x9: address = uint16_t(base + fetchWord()); idle(3); break;
        case 0xb: address = uint16_t(base + d()); idle(5); break;
        case 0xc: address = uint16_t(int8_t(fetch())); address = uint16_t(address + r.pc); idle(1); break;
        case 0xd: address = fetchWord(); address = uint16_t(address + r.pc); idle(4); break;
        case 0xf: address = fetchWord(); idle(1); break;
        default: illegal = true; break;
        }
        if (post & 0x10)
        {
            address = readWord(address);
            idle();
        }
        return address;
    }

    // The operand address for columns 1, 2 and 3 of each half of the opcode map.
    uint16_t effective(int column)
    {
        return column == 1 ? direct() : column == 2 ? indexed() : extended();
    }

    // ---- arithmetic ----

    uint8_t add(uint8_t left, uint8_t right, bool carry)
    {
        const unsigned sum = left + right + carry;
        flag(H, (left ^ right ^ sum) & 0x10);
        flag(V, (left ^ sum) & (right ^ sum) & 0x80);
        flag(C, sum & 0x100);
        signs(uint8_t(sum));
        return uint8_t(sum);
    }

    uint8_t subtract(uint8_t left, uint8_t right, bool borrow)
    {
        const unsigned difference = left - right - borrow;
        flag(V, (left ^ right) & (left ^ difference) & 0x80);
        flag(C, difference & 0x100);
        signs(uint8_t(difference));
        return uint8_t(difference);
    }

    uint16_t addWord(uint16_t left, uint16_t right)
    {
        const uint32_t sum = uint32_t(left) + right;
        flag(V, (left ^ sum) & (right ^ sum) & 0x8000);
        flag(C, sum & 0x10000);
        signsWord(uint16_t(sum));
        return uint16_t(sum);
    }

    uint16_t subtractWord(uint16_t left, uint16_t right)
    {
        const uint32_t difference = uint32_t(left) - right;
        flag(V, (left ^ right) & (left ^ difference) & 0x8000);
        flag(C, difference & 0x10000);
        signsWord(uint16_t(difference));
        return uint16_t(difference);
    }

    uint8_t logic(uint8_t value)
    {
        signs(value);
        flag(V, false);
        return value;
    }

    uint16_t logicWord(uint16_t value)
    {
        signsWord(value);
        flag(V, false);
        return value;
    }

    // The one-operand row of the opcode map: NEG, COM, LSR, ROR, ASR, ASL, ROL, DEC, INC, TST, CLR.
    uint8_t modify(int operation, uint8_t value)
    {
        const bool carry = has(C);
        uint8_t result = value;
        switch (operation)
        {
        case 0x0: return subtract(0, value, false);
        case 0x3: result = logic(uint8_t(~value)); flag(C, true); return result;
        case 0x4: result = uint8_t(value >> 1); flag(C, value & 1); break;
        case 0x6: result = uint8_t(value >> 1 | carry << 7); flag(C, value & 1); break;
        case 0x7: result = uint8_t(value >> 1 | (value & 0x80)); flag(C, value & 1); break;
        case 0x8: result = uint8_t(value << 1); flag(C, value & 0x80); flag(V, (value ^ result) & 0x80); break;
        case 0x9: result = uint8_t(value << 1 | carry); flag(C, value & 0x80); flag(V, (value ^ result) & 0x80); break;
        case 0xa: result = uint8_t(value - 1); flag(V, value == 0x80); break;
        case 0xc: result = uint8_t(value + 1); flag(V, value == 0x7f); break;
        case 0xd: return logic(value);
        case 0xf: result = logic(0); flag(C, false); return result;
        default: illegal = true; return value;
        }
        signs(result);
        return result;
    }

    void modifyMemory(int operation, uint16_t address)
    {
        const uint8_t result = modify(operation, bus.read(address));
        idle();
        if (operation == 0xd)
            idle();
        else if (!illegal)
            bus.write(address, result);
    }

    void decimalAdjust()
    {
        const uint8_t low = r.a & 0x0f, high = r.a >> 4;
        uint8_t correction = 0;
        if (has(H) || low > 9)
            correction |= 0x06;
        if (has(C) || high > 9 || (high > 8 && low > 9))
            correction |= 0x60;
        const unsigned sum = r.a + correction;
        r.a = uint8_t(sum);
        signs(r.a);
        flag(V, false);
        flag(C, has(C) || (sum & 0x100));
    }

    // ---- register transfers ----

    uint16_t transferSource(int code) const
    {
        switch (code)
        {
        case 0x0: return d();
        case 0x1: return r.x;
        case 0x2: return r.y;
        case 0x3: return r.u;
        case 0x4: return r.s;
        case 0x5: return r.pc;
        case 0x8: return uint16_t(0xff00 | r.a);
        case 0x9: return uint16_t(0xff00 | r.b);
        case 0xa: return uint16_t(0xff00 | r.cc);
        case 0xb: return uint16_t(0xff00 | r.dp);
        default: return 0xffff;
        }
    }

    void transferTarget(int code, uint16_t value)
    {
        switch (code)
        {
        case 0x0: setD(value); break;
        case 0x1: r.x = value; break;
        case 0x2: r.y = value; break;
        case 0x3: r.u = value; break;
        case 0x4: r.s = value; break;
        case 0x5: r.pc = value; break;
        case 0x8: r.a = uint8_t(value); break;
        case 0x9: r.b = uint8_t(value); break;
        case 0xa: r.cc = uint8_t(value); break;
        case 0xb: r.dp = uint8_t(value); break;
        default: illegal = true; break;
        }
    }

    void pushSelected(uint16_t& stack, uint16_t other)
    {
        const uint8_t selected = fetch();
        idle(3);
        if (selected & 0x80) pushWord(stack, r.pc);
        if (selected & 0x40) pushWord(stack, other);
        if (selected & 0x20) pushWord(stack, r.y);
        if (selected & 0x10) pushWord(stack, r.x);
        if (selected & 0x08) push(stack, r.dp);
        if (selected & 0x04) push(stack, r.b);
        if (selected & 0x02) push(stack, r.a);
        if (selected & 0x01) push(stack, r.cc);
    }

    void pullSelected(uint16_t& stack, uint16_t& other)
    {
        const uint8_t selected = fetch();
        idle(2);
        if (selected & 0x01) r.cc = pull(stack);
        if (selected & 0x02) r.a = pull(stack);
        if (selected & 0x04) r.b = pull(stack);
        if (selected & 0x08) r.dp = pull(stack);
        if (selected & 0x10) r.x = pullWord(stack);
        if (selected & 0x20) r.y = pullWord(stack);
        if (selected & 0x40) other = pullWord(stack);
        if (selected & 0x80) r.pc = pullWord(stack);
        idle();
    }

    // ---- control flow ----

    bool condition(int code) const
    {
        bool holds = false;
        switch (code >> 1)
        {
        case 0: holds = true; break;
        case 1: holds = !has(C) && !has(Z); break;
        case 2: holds = !has(C); break;
        case 3: holds = !has(Z); break;
        case 4: holds = !has(V); break;
        case 5: holds = !has(N); break;
        case 6: holds = has(N) == has(V); break;
        case 7: holds = has(N) == has(V) && !has(Z); break;
        }
        return holds != bool(code & 1);
    }

    void call(uint16_t target)
    {
        idle(2);
        pushWord(r.s, r.pc);
        r.pc = target;
    }

    void returnFromInterrupt()
    {
        idle();
        r.cc = pull(r.s);
        if (has(E))
        {
            r.a = pull(r.s);
            r.b = pull(r.s);
            r.dp = pull(r.s);
            r.x = pullWord(r.s);
            r.y = pullWord(r.s);
            r.u = pullWord(r.s);
        }
        r.pc = pullWord(r.s);
        idle();
    }

    // ---- decoding ----

    // Opcodes 0x80 to 0xff: an accumulator or a word register against an operand.
    void operate(uint8_t opcode)
    {
        const int column = opcode >> 4 & 3;
        const int operation = opcode & 0x0f;
        const bool second = opcode & 0x40;
        uint8_t& accumulator = second ? r.b : r.a;

        if (opcode == 0x8d)
        {
            const int8_t offset = int8_t(fetch());
            idle();
            call(uint16_t(r.pc + offset));
            return;
        }
        if (column == 0 && (operation == 0x7 || operation == 0xf || opcode == 0xcd))
        {
            illegal = true;
            return;
        }

        const uint16_t address = column ? effective(column) : 0;
        const auto byte = [&] { return column ? bus.read(address) : fetch(); };
        const auto word = [&] { return column ? readWord(address) : fetchWord(); };

        switch (operation)
        {
        case 0x0: accumulator = subtract(accumulator, byte(), false); break;
        case 0x1: subtract(accumulator, byte(), false); break;
        case 0x2: accumulator = subtract(accumulator, byte(), has(C)); break;
        case 0x3:
            setD(second ? addWord(d(), word()) : subtractWord(d(), word()));
            idle();
            break;
        case 0x4: accumulator = logic(accumulator & byte()); break;
        case 0x5: logic(accumulator & byte()); break;
        case 0x6: accumulator = logic(byte()); break;
        case 0x7: bus.write(address, logic(accumulator)); break;
        case 0x8: accumulator = logic(accumulator ^ byte()); break;
        case 0x9: accumulator = add(accumulator, byte(), has(C)); break;
        case 0xa: accumulator = logic(accumulator | byte()); break;
        case 0xb: accumulator = add(accumulator, byte(), false); break;
        case 0xc:
            if (second)
                setD(logicWord(word()));
            else
            {
                subtractWord(r.x, word());
                idle();
            }
            break;
        case 0xd:
            if (second)
                writeWord(address, logicWord(d()));
            else
                call(address);
            break;
        case 0xe: (second ? r.u : r.x) = logicWord(word()); break;
        case 0xf: writeWord(address, logicWord(second ? r.u : r.x)); break;
        }
    }

    void compareWord(uint16_t left, int column)
    {
        const uint16_t right = column ? readWord(effective(column)) : fetchWord();
        subtractWord(left, right);
        idle();
    }

    // The second page of opcodes, behind the prefix 0x10.
    void executeSecondPage()
    {
        const uint8_t opcode = fetch();
        const int column = opcode >> 4 & 3;
        if (opcode > 0x20 && opcode < 0x30)
        {
            const uint16_t offset = fetchWord();
            idle();
            if (condition(opcode & 0x0f))
            {
                idle();
                r.pc = uint16_t(r.pc + offset);
            }
            return;
        }
        if (opcode == 0x3f)
        {
            softwareInterrupt(0xfff4, 0);
            return;
        }
        switch (opcode & 0xcf)
        {
        case 0x83: compareWord(d(), column); break;
        case 0x8c: compareWord(r.y, column); break;
        case 0x8e: r.y = logicWord(column ? readWord(effective(column)) : fetchWord()); break;
        case 0xce: r.s = logicWord(column ? readWord(effective(column)) : fetchWord()); break;
        case 0x8f:
        case 0xcf:
            if (column)
            {
                const uint16_t address = effective(column);
                writeWord(address, logicWord(opcode & 0x40 ? r.s : r.y));
                break;
            }
            illegal = true;
            break;
        default: illegal = true; break;
        }
    }

    // The third page of opcodes, behind the prefix 0x11.
    void executeThirdPage()
    {
        const uint8_t opcode = fetch();
        if (opcode == 0x3f)
            softwareInterrupt(0xfff2, 0);
        else if ((opcode & 0xcf) == 0x83)
            compareWord(r.u, opcode >> 4 & 3);
        else if ((opcode & 0xcf) == 0x8c)
            compareWord(r.s, opcode >> 4 & 3);
        else
            illegal = true;
    }

    void loadAddress(uint16_t& target, bool setsZero)
    {
        const uint16_t address = indexed();
        target = address;
        if (setsZero)
            flag(Z, address == 0);
        idle();
    }

    void execute(uint8_t opcode)
    {
        if (opcode >= 0x80)
        {
            operate(opcode);
            return;
        }
        const int operation = opcode & 0x0f;
        switch (opcode >> 4)
        {
        case 0x0:
        case 0x6:
        case 0x7:
        {
            const uint16_t address = effective(opcode < 0x10 ? 1 : (opcode >> 4) - 4);
            if (operation == 0xe)
                r.pc = address;
            else
                modifyMemory(operation, address);
            return;
        }
        case 0x4:
        case 0x5:
        {
            uint8_t& accumulator = opcode & 0x10 ? r.b : r.a;
            if (operation == 0xe)
                illegal = true;
            else
                accumulator = modify(operation, accumulator);
            idle();
            return;
        }
        case 0x2:
        {
            const int8_t offset = int8_t(fetch());
            idle();
            if (condition(operation))
                r.pc = uint16_t(r.pc + offset);
            return;
        }
        }

        switch (opcode)
        {
        case 0x10: executeSecondPage(); break;
        case 0x11: executeThirdPage(); break;
        case 0x12: idle(); break;
        case 0x13: idle(); waiting = Waiting::sync; break;
        case 0x16:
        {
            const uint16_t offset = fetchWord();
            idle(2);
            r.pc = uint16_t(r.pc + offset);
            break;
        }
        case 0x17:
        {
            const uint16_t offset = fetchWord();
            idle(2);
            call(uint16_t(r.pc + offset));
            break;
        }
        case 0x19: decimalAdjust(); idle(); break;
        case 0x1a: r.cc |= fetch(); idle(); break;
        case 0x1c: r.cc &= fetch(); idle(); break;
        case 0x1d: r.a = r.b & 0x80 ? 0xff : 0; signsWord(d()); idle(); break;
        case 0x1e:
        {
            const uint8_t post = fetch();
            const uint16_t left = transferSource(post >> 4), right = transferSource(post & 0x0f);
            transferTarget(post >> 4, right);
            transferTarget(post & 0x0f, left);
            idle(6);
            break;
        }
        case 0x1f:
        {
            const uint8_t post = fetch();
            transferTarget(post & 0x0f, transferSource(post >> 4));
            idle(4);
            break;
        }
        case 0x30: loadAddress(r.x, true); break;
        case 0x31: loadAddress(r.y, true); break;
        case 0x32: loadAddress(r.s, false); break;
        case 0x33: loadAddress(r.u, false); break;
        case 0x34: pushSelected(r.s, r.u); break;
        case 0x35: pullSelected(r.s, r.u); break;
        case 0x36: pushSelected(r.u, r.s); break;
        case 0x37: pullSelected(r.u, r.s); break;
        case 0x39: idle(); r.pc = pullWord(r.s); idle(); break;
        case 0x3a: r.x = uint16_t(r.x + r.b); idle(2); break;
        case 0x3b: returnFromInterrupt(); break;
        case 0x3c:
            r.cc &= fetch();
            idle();
            pushAll();
            waiting = Waiting::stacked;
            break;
        case 0x3d:
        {
            const uint16_t product = uint16_t(r.a * r.b);
            setD(product);
            flag(Z, product == 0);
            flag(C, product & 0x80);
            idle(10);
            break;
        }
        case 0x3f: softwareInterrupt(0xfffa, I | F); break;
        default: illegal = true; break;
        }
    }
};
