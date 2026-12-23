# Vendored H3 prompt validator; optional upstream comparison in h3lint.py.
#!/usr/bin/env python3
"""Self-check of H3 Ref2VA prompts (six-section format of references/ref-en.txt).
Local addition to the h3-prompt-writing skill (2026-11-12), NOT an official MiniMax validator.

Errors = breaks a rule written in ref-en.txt / base-en.txt (sections, labels, retention markers,
cut phrases and times, speaker IDs, <d> blocks, sound sections).
Warnings = patterns that failed in the local A/B tests (references/local-tested-notes.md):
negations, emotion labels, wipers in the picture, beat times outside their shot, very short shots.
Cross-clip checks (several files): every label has one identical definition line, the style opening
is identical, and with --voices each speaking subject keeps the same voice descriptor.

usage: python -X utf8 -I check_ref2va.py REPORT|- [--official] [--voices VOICES.json] FILE|SECONDS ...
  REPORT       report file to write, or - to print it
  --official   also check the complete example in references/ref-en.txt (calibration)
  --voices     JSON object {"Subject 1": "a soft young female voice ...", ...}
  FILE|SECONDS prompt file and the real clip length in seconds (frames / 24, e.g. 243 frames = 10.125)"""
import json
import os
import re
import sys

SECTIONS = ['subject_definitions', 'summary', 'retention_analysis',
            'detailed_description', 'overall_soundscape', 'non_diegetic_music']
TASKS = {'keyframe completion', 'reference generation', 'video editing',
         'video continuation', 'audio reuse', 'audio reference'}
VIS = {'fully_preserved', 'partially_preserved', 'attribute_transfer', 'weak_reference'}
AUD = {'fully_copy', 'partially_copy', 'reference', 'weak_reference'}
LABEL = re.compile(r'<(Subject|Picture|Video|Audio) (\d+)>')
CJK = re.compile('[\u2e80-\u9fff\u3000-\u303f\uff00-\uffef]')
BAD_D = re.compile('[\u2026~\uff5e\u2014\u2015]|[\U0001F300-\U0001FAFF\u2600-\u27BF]')
D_BLOCK = re.compile(r'<d>(.*?)</d>', re.S)
CUT = re.compile(r'^\[Shot (\d+)\] At (\d\d):(\d\d)\.(\d\d\d), (?:the camera cuts to|the shot cuts to|'
                 r'the shot transitions to|the shot changes to|the shot switches to)\b')
RET_SUBJ = re.compile(r'^<Subject (\d+)> \(appears in ((?:\[Shot \d+\](?:, )?)+)\): (\w+) - \S.*$')
RET_AUD = re.compile(r'^<Audio (\d+)>: (\w+) - \S.*$')
RET_PV = re.compile(r'^<(Picture|Video) (\d+)> \(.+\): (\w+) - \S.*$')
MOOD = ['emotional', 'melancholic', 'romantic', 'beautiful', 'dreamy', 'epic', 'touching', 'uplifting', 'nostalgic']
SENT = re.compile(r'[.!?](?:\s|$)')
SPK = re.compile(r'\((S\d+(?:,S\d+)*)\)')
OFFICIAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'references', 'ref-en.txt')
GRID = [17 * k + 5 for k in range(1, 40)]  # valid local clip lengths in frames at 24 fps
# negations that held in the local tests; they are removed before looking for other negations
NEG_OK = [re.compile(p, re.I) for p in (
    r'\bdo(?:es)? not speak\b', r'\blips do not move as if speaking\b', r'\bface is never seen\b',
    r'\bnever turns? (?:toward|towards) the camera\b', r'\bappears only once in frame, with no [^.]*')]
NEG = re.compile(r"\b(?:no|not|never|without|none|nobody|nothing)\b|n't\b", re.I)
LABEL_WORDS = ['micro-expression', 'microexpression', 'micro expression', 'subtle expression', 'complex emotion',
               'mixed emotion', 'conflicted', 'heartbroken', 'devastated', 'turmoil']
WIPER = re.compile(r'\bwipers?\b[^.]*\b(?:sweep|sweeps|swipe|swipes|swing|swings|pass|passes|cross|crosses|across)\b', re.I)
BEAT = re.compile(r'\b(?:at about|at around|around|by|at|after about)\s+(\d+(?:\.\d+)?)\s+seconds?\b', re.I)
MOVE = re.compile(r'\b(?:push(?:es|ing)?[- ]in|pull(?:s|ing)?[- ](?:out|back)|pans?|tilts?|trucks?|tracking|arcs?|orbits?|'
                  r'shakes? (?:slightly|strongly)|handheld|dolly|zoom(?:s|ing)? (?:in|out))\b', re.I)
MOVE_FLAT = re.compile(r'\b(?:push(?:es|ing)?[- ]in|pull(?:s|ing)?[- ](?:out|back)|pans?|tilts?|trucks?|tracking|arcs?|'
                       r'orbits?|dolly|zoom(?:s|ing)? (?:in|out))\b', re.I)
FACE_CUES = re.compile(r'inner brows|eyes grow wet|presses (?:her|his) lips|lips press|jaw tightens|jaw clenches|'
                       r'chin trembles|swallows|brows (?:lower|draw)', re.I)
STOP = re.compile(r'\b(?:stops?|comes? to rest|settles?)\b[^.]{0,60}?\b(?:at about|by about|at)\s+\d+(?:\.\d+)?\s+seconds?|'
                  r'\bat about \d+(?:\.\d+)? seconds?,? the (?:camera|pan|push|move|arc)\b[^.]{0,40}?\b(?:stops?|comes? to rest|settles?)\b', re.I)


def parse_sections(text):
    lines = text.replace('\r\n', '\n').split('\n')
    hdr = re.compile(r'^(%s):[ \t]*(.*)$' % '|'.join(SECTIONS))
    marks = [(i, m.group(1), m.group(2)) for i, ln in enumerate(lines) for m in [hdr.match(ln)] if m]
    out = []
    for k, (i, name, inline) in enumerate(marks):
        end = marks[k + 1][0] if k + 1 < len(marks) else len(lines)
        body = [b.rstrip() for b in ([inline] if inline.strip() else []) + lines[i + 1:end]]
        while body and not body[0].strip():
            body.pop(0)
        while body and not body[-1].strip():
            body.pop()
        out.append((name, body))
    return out


def check(text, duration=None):
    errs, warns, info = [], [], {}
    secs = parse_sections(text)
    names = [n for n, _ in secs]
    if names != SECTIONS:
        errs.append('sections found %s, expected %s' % (names, SECTIONS))
        return errs, warns, info
    S = dict(secs)
    sd, sm, ra, dd, so, nm = [S[k] for k in SECTIONS]
    full = '\n'.join('\n'.join(v) for v in S.values())
    hits = sorted(set(CJK.findall(D_BLOCK.sub('', full))))
    if hits:
        errs.append('non-English characters outside <d>: %s' % ''.join(hits[:10]))
    if full.count('<d>') != full.count('</d>'):
        errs.append('unbalanced <d> tags')

    first_labels = {}
    for ln in sd:
        m = re.match(r'^<(Subject|Picture|Video|Audio) (\d+)> ', ln)
        if not m:
            errs.append('definition line does not start with a label: %r' % ln[:60])
            continue
        first_labels[(m.group(1), int(m.group(2)))] = ln
    subs = sorted(n for (k, n) in first_labels if k == 'Subject')
    if not subs:
        errs.append('no <Subject N> defined')
    elif subs != list(range(1, len(subs) + 1)):
        errs.append('Subject numbers not contiguous from 1: %s' % subs)
    pics = sorted(set(int(n) for k, n in LABEL.findall('\n'.join(sd)) if k == 'Picture'))
    if pics and pics != list(range(1, len(pics) + 1)):
        errs.append('Picture numbers not contiguous from 1 (they follow the upload order): %s' % pics)
    for (k, n) in first_labels:
        if k == 'Picture':
            warns.append('standalone <Picture %d> line: only for frame / storyboard anchors' % n)
    mentioned = set((k, int(n)) for k, n in LABEL.findall('\n'.join(sd)))
    info['subjects'] = subs
    info['pictures_to_upload'] = len(pics)

    s = ' '.join(sm)
    if len(sm) != 1:
        errs.append('summary must be one paragraph (%d lines)' % len(sm))
    m = re.match(r'^\[([^\]]+)\] \S', s)
    if not m:
        errs.append('summary must begin with [task type]')
    else:
        tasks = m.group(1).split(' + ')
        for t in tasks:
            if t not in TASKS:
                errs.append('unknown task type %r' % t)
        if len(set(tasks)) != len(tasks):
            errs.append('task type repeated')
        info['task_types'] = tasks
    new = set((k, int(n)) for k, n in LABEL.findall(s)) - mentioned
    if new:
        errs.append('summary uses labels not defined earlier: %s' % sorted(new))
    if len(s.split()) > 90:
        warns.append('summary is long (%d words)' % len(s.split()))

    ret = {}
    for ln in ra:
        if re.search(r'\(S\d', ln):
            errs.append('(Sx) appears in retention_analysis')
        m = RET_SUBJ.match(ln)
        if m:
            n = int(m.group(1))
            if m.group(3) not in VIS:
                errs.append('Subject %d: bad relationship marker %s' % (n, m.group(3)))
            if ('Subject', n) in ret:
                errs.append('Subject %d has two retention lines' % n)
            ret[('Subject', n)] = [int(x) for x in re.findall(r'\[Shot (\d+)\]', m.group(2))]
            continue
        m = RET_AUD.match(ln)
        if m:
            if m.group(2) not in AUD:
                errs.append('Audio %s: bad relationship marker %s' % (m.group(1), m.group(2)))
            ret[('Audio', int(m.group(1)))] = None
            continue
        m = RET_PV.match(ln)
        if m:
            if m.group(3) not in VIS:
                errs.append('%s %s: bad relationship marker' % (m.group(1), m.group(2)))
            ret[(m.group(1), int(m.group(2)))] = None
            continue
        errs.append('retention line not in the official shape: %r' % ln[:70])
    for key in first_labels:
        if key[0] in ('Subject', 'Audio') and key not in ret:
            errs.append('no retention line for %s %d' % key)
    for key in ret:
        if key not in first_labels:
            errs.append('retention line for %s %d without a definition line' % key)

    dtext = '\n'.join(dd)
    marks = [(m.start(), int(m.group(1))) for m in re.finditer(r'\[Shot (\d+)\]', dtext)]
    if not marks or marks[0][1] != 1:
        errs.append('detailed_description must contain [Shot 1]')
        return errs, warns, info
    style = dtext[:marks[0][0]].strip()
    info['style'] = style
    nsent = len(SENT.findall(style))
    if not (1 <= nsent <= 2):
        errs.append('style opening before [Shot 1] should be 1-2 sentences (found %d)' % nsent)
    shots = []
    for i, (pos, n) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(dtext)
        shots.append((n, dtext[pos:end].strip()))
    if [n for n, _ in shots] != list(range(1, len(shots) + 1)):
        errs.append('shot numbers not sequential: %s' % [n for n, _ in shots])
    times = [0.0]
    for n, t in shots:
        if n == 1:
            if re.match(r'^\[Shot 1\] At \d\d:\d\d', t):
                errs.append('[Shot 1] must not carry a timestamp')
            continue
        m = CUT.match(t)
        if not m:
            errs.append('[Shot %d] must start "At MM:SS.mmm, the camera cuts to ..." (or another allowed cut phrase)' % n)
            continue
        sec = int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000.0
        if sec <= times[-1]:
            errs.append('[Shot %d] time %.3f is not after previous %.3f' % (n, sec, times[-1]))
        times.append(sec)
    info['shots'] = len(shots)
    info['cut_times'] = times[1:]
    if duration is not None:
        frames = min(GRID, key=lambda f: abs(f - duration * 24))
        info['nearest_clip_length'] = '%d frames = %.3f s' % (frames, frames / 24.0)
        if not (124 <= frames <= 362):
            warns.append('clip length outside the trained range of about 124-362 frames (5.2-15.1 s)')
        if times[-1] >= duration:
            errs.append('last cut at %.3f s is not inside duration %.2f s' % (times[-1], duration))
        elif duration - times[-1] < 1.0:
            warns.append('last shot is shorter than 1 s')
        bounds = list(zip(times, times[1:] + [duration]))
        info['shot_lengths'] = [round(b - a, 2) for a, b in bounds]
        for (n, _), (a, b) in zip(shots, bounds[:-1]):
            if b - a < 1.0:
                warns.append('[Shot %d] lasts %.2f s (shots under 1 s are untested locally)' % (n, b - a))
    plain = D_BLOCK.sub('', dtext)
    wc = len(plain.split())
    info['detailed_words'] = wc
    info['detailed_words_labels_as_one'] = len(LABEL.sub('LBL', plain).split())
    info['detailed_words_hyphen_split'] = len(re.findall(r"[A-Za-z0-9']+", LABEL.sub('LBL', plain)))
    if not (350 <= wc <= 500):
        warns.append('detailed_description is %d words (guide: normally 350-500 for generation tasks)' % wc)

    # patterns that failed in the local A/B tests (see references/local-tested-notes.md)
    for sent in re.split(r'(?<=[.!?])\s+', plain):
        rest = sent
        for p in NEG_OK:
            rest = p.sub('', rest)
        m = NEG.search(rest)
        if m:
            snippet = rest[max(0, m.start() - 60):m.end() + 40].strip()
            warns.append('negation (unreliable in local tests, prefer a positive description): %r' % ('...' + snippet + '...'))
    low = plain.lower()
    for w in LABEL_WORDS:
        if w in low:
            warns.append('emotion label %r (labels gave flat faces; write timed beats of visible muscle actions)' % w)
    for m in WIPER.finditer(plain):
        warns.append('moving wipers in the picture (they swept between camera and face in tests; '
                     'keep them in the sound or behind the subject): %r' % m.group(0)[:80])
    bounds_all = list(zip(times, times[1:] + [duration if duration is not None else float('inf')]))
    if len(bounds_all) != len(shots):
        bounds_all = []  # a cut line failed to parse (already an error); skip the beat check
    for (n, t), (a, b) in zip(shots, bounds_all):
        for m in BEAT.finditer(D_BLOCK.sub('', t)):
            x = float(m.group(1))
            if not (a - 0.05 <= x <= b + 0.05):
                warns.append('[Shot %d] beat time %.2f s lies outside this shot (%.2f-%.2f s); '
                             'write beat times in clip time' % (n, x, a, b))
    # v3/v4 tests: lines start 1-2 s late; moves overshoot their stop; push-ins flatten faces (handheld does not)
    for (n, t), (a, b) in zip(shots, bounds_all):
        p = D_BLOCK.sub('', t)
        if '<d>' in t and b - a < 3.0:
            warns.append('[Shot %d] has dialogue but lasts %.2f s (lines started 1-2 s late in tests; '
                         'give a dialogue shot about 3 s)' % (n, b - a))
        if MOVE_FLAT.search(p) and FACE_CUES.search(p):
            warns.append('[Shot %d] facial beats in a shot with a push/pull/pan/arc (a push-in flattened the face in '
                         'tests; put the beats in a static or handheld shot, or before the move)' % n)
        if MOVE.search(p) and STOP.search(p):
            warns.append('[Shot %d] camera move with a written stop time (push, pan and arc overshot by 1-2.4 s in '
                         'tests; write the stop 1-2 s early, let the move run to the end of the shot, or cut)' % n)
        if re.search(r'dolly zoom|vertigo effect|zolly', p, re.I):
            warns.append('[Shot %d] dolly zoom (it came out as a plain push-in in tests; avoid)' % n)

    events = []
    for m in D_BLOCK.finditer(dtext):
        before = dtext[:m.start()]
        cut = before.rfind('[Shot ')
        seg = before[cut:] if cut >= 0 else before
        ids = SPK.findall(seg)
        events.append((ids[-1] if ids else None, m.group(1), m.start(), m.end()))
    seen = []
    for ids, content, a, b in events:
        if ids is None:
            errs.append('dialogue without a speaker ID before it: %r' % content[:30])
            continue
        for sid in ids.split(','):
            if sid not in seen:
                seen.append(sid)
        if not re.match(r'^\[[A-Za-z]+\] \S', content):
            errs.append('<d> must start with [Language] then the words: %r' % content[:30])
        split_line = re.search(r'(?:<scenetrans>|<cutoff>)\s*$', content.strip())
        if not split_line and not re.search('[\u3002\uff1f\uff01.?!]$', content.strip()):
            errs.append('<d> must end with a sentence-final mark: %r' % content[-12:])
        if split_line and not re.search(r'continues seamlessly across the cut|continues uninterrupted into the next shot|'
                                        r'carries over from the previous shot|remains audible across the transition|'
                                        r'<cutoff>', dtext[b:b + 160] + content):
            errs.append('line split with <scenetrans> but no official continuity phrase right after it')
        if BAD_D.search(content):
            errs.append('<d> contains decorative punctuation or emoji: %r' % content[:30])
        if 'off-screen voiceover' in dtext[max(0, a - 200):a]:
            if 'lips remain completely closed' not in dtext[b:b + 80]:
                errs.append('voiceover not followed by "lips remain completely closed"')
    expected = ['S%d' % i for i in range(1, len(seen) + 1)]
    if seen != expected:
        errs.append('speaker IDs by first vocal event are %s, expected %s' % (seen, expected))
    ids_in_text = set()
    for grp in SPK.findall(dtext):
        ids_in_text.update(grp.split(','))
    if ids_in_text - set(seen):
        errs.append('speaker IDs without any dialogue: %s' % sorted(ids_in_text - set(seen)))
    info['speakers'] = seen
    info['dialogue_lines'] = [c for _, c, _, _ in events]

    used = set()
    for n, t in shots:
        labs = set((k, int(x)) for k, x in LABEL.findall(t))
        used |= labs
        for lab in labs:
            if lab not in mentioned:
                errs.append('[Shot %d] uses undefined label %s %d' % (n, lab[0], lab[1]))
            if lab[0] == 'Subject' and lab in ret and ret[lab] is not None and n not in ret[lab]:
                errs.append('[Shot %d] writes %s %d but retention_analysis does not list this shot' % (n, lab[0], lab[1]))
        for lab, listed in ret.items():
            if lab[0] == 'Subject' and listed and n in listed and lab not in labs:
                warns.append('retention lists %s %d in [Shot %d] but that shot text never writes the label' % (lab[0], lab[1], n))
    for key in first_labels:
        if key[0] == 'Subject' and key not in used:
            errs.append('Subject %d is never used in detailed_description' % key[1])

    so_text = ' '.join(so)
    if '<d>' in so_text:
        errs.append('dialogue repeated in overall_soundscape')
    ns = len(SENT.findall(so_text))
    if so_text.strip() != 'N/A' and not (1 <= ns <= 4):
        errs.append('overall_soundscape should be 1-4 sentences (found %d)' % ns)
    nm_text = ' '.join(nm)
    info['music'] = 'N/A' if nm_text.strip() == 'N/A' else 'described'
    if nm_text.strip() != 'N/A':
        nn = len(SENT.findall(nm_text))
        if not (1 <= nn <= 3):
            errs.append('non_diegetic_music should be 1-3 sentences or N/A (found %d)' % nn)
        for w in MOOD:
            if w in nm_text.lower():
                warns.append('abstract mood word in non_diegetic_music: %r' % w)
    return errs, warns, info


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    out_path, args = sys.argv[1], sys.argv[2:]
    voices = {}
    if '--voices' in args:
        i = args.index('--voices')
        voices = json.load(open(args[i + 1], encoding='utf-8'))
        del args[i:i + 2]
    lines, texts, styles, failed = [], {}, {}, False
    for a in args:
        if a == '--official':
            raw = open(OFFICIAL, encoding='utf-8').read()
            text = re.search(r'```text\n(subject_definitions:.*?)\n```', raw, re.S).group(1)
            label, dur = 'OFFICIAL EXAMPLE (calibration, read in memory only)', None
        else:
            p, sep, d = a.rpartition('|')
            if not sep:
                sys.exit('give each prompt as FILE|SECONDS (the real clip length), got %r' % a)
            label, text, dur = os.path.basename(p), open(p, encoding='utf-8').read(), float(d)
            texts[label] = text
        errs, warns, info = check(text, dur)
        if a != '--official':
            styles[label] = info.pop('style', None)
            failed = failed or bool(errs)
        else:
            info.pop('style', None)
        lines.append('=== %s : %s' % (label, 'PASS' if not errs else 'FAIL'))
        lines += ['  %s = %s' % (k, v) for k, v in info.items()]
        lines += ['  ERROR: ' + e for e in errs] + ['  warn : ' + w for w in warns] + ['']

    if len(texts) > 1:
        lines.append('=== cross-clip consistency')
        per_label = {}
        for lab, t in texts.items():
            for ln in dict(parse_sections(t))['subject_definitions']:
                m = re.match(r'^(<(?:Subject|Picture|Video|Audio) \d+>) ', ln)
                if m:
                    per_label.setdefault(m.group(1), set()).add(ln)
        diff = sorted(k for k, v in per_label.items() if len(v) > 1)
        if diff:
            lines.append('  ERROR: definition lines differ between clips for %s' % diff)
            failed = True
        else:
            lines.append('  every label has one identical definition line in all clips that use it: %s' % sorted(per_label))
        if len(set(styles.values())) == 1:
            lines.append('  style opening identical in all clips: yes')
        else:
            lines.append('  ERROR: style opening differs between clips')
            failed = True
        for lab, t in texts.items():
            dtext = '\n'.join(dict(parse_sections(t))['detailed_description'])
            for subj, desc in voices.items():
                if not re.search(r'<%s> \(S\d+\)' % re.escape(subj), dtext):
                    continue
                if desc in dtext:
                    lines.append('  %s: %s speaks, standard voice descriptor present' % (lab, subj))
                else:
                    lines.append('  ERROR: %s: %s speaks but the standard voice descriptor is missing' % (lab, subj))
                    failed = True
        lines.append('')
    lines.append('OVERALL: ' + ('FAIL' if failed else 'PASS'))
    report = '\n'.join(lines) + '\n'
    if out_path == '-':
        sys.stdout.write(report)
    else:
        open(out_path, 'w', encoding='utf-8').write(report)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
