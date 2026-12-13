"""Insert PPU block-coverage probes into the lifted C++.

The lifter emits one label per guest basic block and one function per guest
function, so a text pass over work/recompiled/*.cpp is enough to record which
blocks execute.  Run after a re-lift; the generated files are otherwise
untouched by this project.

The probe is an inline macro (a compare plus a byte store), not a function
call: a call per block slowed the boot so far down that 25 s produced no
progress at all.

    python tools/trace_instrument.py            # instrument in place
    python tools/trace_instrument.py --revert   # strip the probes
"""
import glob
import re
import sys

DECL = (
    'extern "C" { extern unsigned char* ppu_trace_bits_g; '
    'extern int ppu_trace_on_g; }\n'
    '#define PPU_TRH(ea) do { if (ppu_trace_on_g) '
    'ppu_trace_bits_g[(ea)>>2] |= (unsigned char)(1u<<((ea)&3u)); } while (0)\n'
)
MARK = '    PPU_TRH(0x{0:08X}u);\n'
FUNC_RE = re.compile(r'^void (func_[0-9A-Fa-f]{8})\(ppu_context\* ctx\) \{')
LABEL_RE = re.compile(r'^(loc_([0-9A-Fa-f]{8})):')


def main():
    revert = '--revert' in sys.argv
    func_only = '--func-only' in sys.argv
    files = sorted(glob.glob('work/recompiled/*.cpp'))
    touched = 0
    for path in files:
        src = open(path, 'rb').read().decode('latin-1')
        if revert:
            out = '\n'.join(l for l in src.split('\n')
                            if 'PPU_TRH(' not in l and 'ppu_trace_bits_g' not in l)
        else:
            out_lines = []
            n = 0
            for line in src.split('\n'):
                fm = FUNC_RE.match(line)
                if fm:
                    out_lines.append(line)
                    out_lines.append(MARK.format(int(fm.group(1)[5:], 16)))
                    n += 1
                    continue
                lm = None if func_only else LABEL_RE.match(line)
                if lm:
                    out_lines.append(line)
                    out_lines.append(MARK.format(int(lm.group(2), 16)))
                    n += 1
                    continue
                out_lines.append(line)
            out = '\n'.join(out_lines)
            if n and 'PPU_TRH(ea)' not in out:
                out = DECL + out
        if out != src:
            open(path, 'wb').write(out.encode('latin-1'))
            touched += 1
    print('touched %d file(s), %s' % (touched, 'reverted' if revert else 'instrumented'))


if __name__ == '__main__':
    main()
