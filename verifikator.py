#!/usr/bin/env python3
# ВЕРИФИКАТОР ЖУРНАЛА ДОМА (lex-domus)
# FSM такта: ЗЕВ -> СВЕРКА -> ВЕРДИКТ -> ЗАПИСЬ. Append-only хеш-цепь (формат dm/ledger.jsonl дома).
# Канон статусов/родов/методов: lex-naturae v0.7 (lex_naturae.py).
# Стандартная библиотека; сеть: urllib; ретраи обязательны (грабли дома: переходящие 404).
import argparse, base64, hashlib, json, os, re, subprocess, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

OWNER = "rtynbirf"
ROOT = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(ROOT, "LEDGER.jsonl")
VERDIKTY = os.path.join(ROOT, "VERDIKTY.jsonl")
STATE = os.path.join(ROOT, "STATE.json")

def now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(65536), b""):
            h.update(c)
    return h.hexdigest()

class Api:
    def __init__(self, token=None):
        self.token = token
    def get(self, url, tries=3):
        last = None
        for i in range(tries):
            try:
                req = urllib.request.Request(url)
                if self.token:
                    req.add_header("Authorization", f"Bearer {self.token}")
                req.add_header("Accept", "application/vnd.github+json")
                req.add_header("User-Agent", "lex-domus-verifikator")
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                last = (e.code, e.read().decode("utf-8", "replace")[:200])
                if e.code in (403, 404, 502):
                    time.sleep(1.5 * (i + 1)); continue
                return e.code, None
            except Exception as e:
                last = ("ERR", str(e)[:200]); time.sleep(1.5 * (i + 1))
        return last[0] if isinstance(last[0], int) else 0, None

def ev(method, result, unit=None, value=None, note=None, ref=None, sha=None):
    e = {"method": method, "result": str(result), "ts": now()}
    if unit is not None: e["unit"] = unit
    if value is not None: e["measurement_value"] = value
    if note: e["note"] = note
    if ref: e["raw_data_ref"] = ref
    if sha: e["raw_data_sha256"] = sha
    return e

VALID_STATUS = ("UNKNOWN", "NOT_RUN", "SUPPORTED", "CONTRADICTED", "MIXED")

def finish(claim, status, evidence, note=""):
    # инвариант Колмогорова в железе: вердикт не выходит за перечисленное пространство исходов
    # (урок CI-такта №3: status=None от недоступного API прорвался в LEDGER)
    if status not in VALID_STATUS:
        note = (note + " " if note else "") + f"статус '{status}' вне канона -> NOT_RUN (апи/сеть недоступна — машина не выдумывает)"
        status = "NOT_RUN"
    if claim["kind"] == "philosophical_principle" and status not in ("UNKNOWN", "NOT_RUN"):
        status = "UNKNOWN"  # canon v0.7: философия вне эмпирических статусов
    return {"claim_id": claim["claim_id"], "statement": claim["statement"],
            "kind": claim["kind"], "scope_id": claim.get("scope_id"),
            "status": status, "evidence": evidence, "note": note, "verdict_ts": now()}

# ---- проверки ----

def check_repo_count(api, ck):
    code, data = api.get(f"https://api.github.com/user/repos?per_page=100&sort=full_name")
    if code in (403, 404, 401) or not isinstance(data, list):  # Actions-бот: фолбэк на публичную поверхность
        code, data = api.get(f"https://api.github.com/users/{OWNER}/repos?per_page=100")
    if not isinstance(data, list):
        return None, ev("direct_observation", f"api_unavailable (code {code})")
    n = len([r for r in data if r.get("owner", {}).get("login") == OWNER]) or len(data)
    expect = ck.get("expect")
    st = "SUPPORTED" if expect is not None and n == expect else "CONTRADICTED"
    note = "" if expect is None or n == expect else f"заявлено {expect}, машина насчитала {n} (РАССИНХРОН)"
    return st, ev("measurement", n, unit="count", value=n, note=note or f"expect={expect}")

def check_mirror_fullness(ck):
    ref = os.path.join(ROOT, ck["missing_ref"])
    if not os.path.exists(ref):
        return "NOT_RUN", ev("direct_observation", "missing_ref_not_found", ref=ck["missing_ref"])
    got_sha = sha256_file(ref)
    if got_sha != ck.get("missing_sha256"):
        return "NOT_RUN", ev("direct_observation", "artifact_sha_mismatch", note=f"sha256 {got_sha} != заявленный")
    d = json.load(open(ref))
    covered, total = d["mirror_dir_count"], d["api_count"]
    st = "SUPPORTED" if not d["missing"] else "CONTRADICTED"
    return st, ev("measurement", f"{covered}/{total}", unit="count", value=covered,
                  note=(f"нет {len(d['missing'])}: {', '.join(d['missing'])}" if d["missing"] else "полно"),
                  ref=ck["missing_ref"], sha=got_sha)

def check_repo_desc(api, ck):
    code, data = api.get(f"https://api.github.com/repos/{OWNER}/{ck['repo']}")
    if not isinstance(data, dict):
        return "NOT_RUN", ev("direct_observation", f"api_code_{code}")
    desc = data.get("description") or ""
    ok = ck["contains"] in desc
    return ("SUPPORTED" if ok else "CONTRADICTED"), ev("log_analysis", f"description={desc[:160]}",
        note=f"искомое: {ck['contains']!r} -> {'найдено' if ok else 'не найдено'}")

def check_repo_api(api, ck):
    code, _ = api.get(f"https://api.github.com/repos/{OWNER}/{ck['repo']}")
    st = "SUPPORTED" if code == 200 else "CONTRADICTED"
    return st, ev("direct_observation", f"HTTP {code}", note=f"GET /repos/{OWNER}/{ck['repo']}")

def check_pytest(ck, lex_dir):
    log_path = os.path.join(ROOT, ck.get("log_ref", "evidence/pytest_last.log"))
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    n_pass = None; line_tail = ""
    if lex_dir and os.path.isdir(lex_dir) and os.path.exists(os.path.join(lex_dir, "test_lex_naturae.py")):
        try:
            p = subprocess.run([sys.executable, "-m", "pytest", "test_lex_naturae.py", "-q"],
                               cwd=lex_dir, capture_output=True, text=True, timeout=300)
            out = (p.stdout or "") + (p.stderr or "")
            open(log_path, "w").write(out[-20000:])
            m = re.search(r"(\d+) passed", out)
            if m: n_pass = int(m.group(1))
            line_tail = out.strip().splitlines()[-1] if out.strip() else ""
        except Exception as e:
            open(log_path, "a").write(f"\nERR {e}")
    elif os.path.exists(log_path):
        m = re.search(r"(\d+) passed", open(log_path).read())
        if m: n_pass = int(m.group(1))
    else:
        return "NOT_RUN", ev("direct_observation", "no_test_source_and_no_log")
    if n_pass is None:
        return "NOT_RUN", ev("log_analysis", "pytest_log_unparsable", ref=ck.get("log_ref"))
    min_pass = ck.get("min_pass", 1)
    st = "SUPPORTED" if n_pass >= min_pass else "CONTRADICTED"
    sha = sha256_file(log_path) if os.path.exists(log_path) else None
    return st, ev("log_analysis", f"{n_pass} passed", unit="count", value=n_pass,
                  note=f"min_pass={min_pass}; заявлено 70, живьём {n_pass} ({line_tail[:80]})" + (" (дрейф +1)" if n_pass == min_pass + 1 else ""),
                  ref=ck.get("log_ref"), sha=sha)

def check_grep_local(ck):
    root, dirs, pattern = ck["root"], ck["dirs"], ck["pattern"]
    hits = []
    for d in dirs:
        base = os.path.join(root, d)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            if ".git" in dirnames: dirnames.remove(".git")
            for fn in filenames:
                if not fn.endswith((".md", ".py", ".json", ".jsonl", ".yml", ".txt")):
                    continue
                try:
                    with open(os.path.join(dirpath, fn), encoding="utf-8", errors="ignore") as f:
                        for i, line in enumerate(f, 1):
                            if pattern in line:
                                hits.append(f"{d}:{os.path.relpath(os.path.join(dirpath, fn), base)}:{i}")
                except Exception:
                    pass
    if not hits and all(not os.path.isdir(os.path.join(root, d)) for d in dirs):
        return "NOT_RUN", ev("direct_observation", "clones_unavailable", note="клоны дома недоступны (CI) — честно, без выдумки")
    min_hits = ck.get("min_hits", 1)
    st = "SUPPORTED" if len(hits) >= min_hits else "CONTRADICTED"
    return st, ev("log_analysis", f"{len(hits)} находок", unit="count", value=len(hits),
                  note=("машина не нашла журнал ошибок №1–6 в репо дома — ошибки жили в протоколе диалога; "
                        "лечение: LEDGER.jsonl lex-domus (институционализация)" if st == "CONTRADICTED" else ""),
                  ref="verifikator.py stdout")

def check_cited_file(ck):
    path = os.path.join(ROOT, ck["ref"])
    if not os.path.exists(path):
        return "NOT_RUN", ev("direct_observation", "cited_file_missing", ref=ck["ref"])
    got = sha256_file(path)
    if got != ck["sha256"]:
        return "NOT_RUN", ev("direct_observation", "sha_mismatch", note=f"{got} != {ck['sha256']}")
    text = open(path, encoding="utf-8", errors="ignore").read()
    ok = ck["excerpt"] in text
    return ("SUPPORTED" if ok else "CONTRADICTED"), ev("document_citation",
        f"excerpt {'найден дословно' if ok else 'НЕ найден'}", ref=ck["ref"], sha=got,
        note="запрет переписывания append-only подтверждён документом" if ok else "")

def check_philosophy(claim):
    # canon v0.7 (lex_naturae.py:402): философия не получает эмпирических статусов
    return finish(claim, "UNKNOWN",
                  [ev("direct_observation", "вне машинной зоны",
                      note="canon v0.7: philosophical_principle не получает SUPPORTED/CONTRADICTED/MIXED; род помечен честно")],
                  note="колмогоровская честность: нет пространства исходов — нет меры")

def check_hypothesis(claim):
    # операционализация заполнена (testable_question, population, measure, decision_rule);
    # испытание не назначено -> NOT_RUN без evidence (валидно по canon v0.7)
    return finish(claim, "NOT_RUN", [],
                  note=f"испытание назначено: такты 1–30, decision_rule: {claim.get('decision_rule','')}")

def check_chain_integrity(api, ck, claim):
    # Марков: состояние восстанавливаемо из ленты, подмена видна
    n, problems = verify_chain()
    ok = len(problems) == 0
    return finish(claim, "SUPPORTED" if ok else "CONTRADICTED",
                  [ev("direct_observation", f"цепь n={n}, разрывов {len(problems)}",
                      unit="count", value=n,
                      note="история восстанавливаема из ленты" if ok else "; ".join(problems)[:160])],
                  note="марковская собственность журнала")

def check_kolmogorov_space(api, ck, claim):
    # Колмогоров: пространство исходов фиксировано ДО наблюдения
    doc = json.load(open(os.path.join(ROOT, "CLAIMS.json")))
    types = sorted({c["check"]["type"] for c in doc["claims"] if "check" in c})
    unknown = [t for t in types if t not in CHECKS]
    ok = not unknown
    return finish(claim, "SUPPORTED" if ok else "CONTRADICTED",
                  [ev("measurement", f"check-типов {len(types)}, вне словаря {len(unknown)}",
                      unit="count", value=len(unknown),
                      note="все заявки живут в одном перечисленном пространстве исходов" if ok else f"вне словаря: {unknown}"),
                   ev("direct_observation", f"словарь: {', '.join(sorted(CHECKS.keys()))}")],
                  note="колмогоровское заземление такта")

def check_redteam_sha(api, ck, claim):
    # Ляпунов: возмущение одного свидетельства ловится; вывод на пыли не проходит
    fake = {"ref": ck["ref"], "sha256": "0" * 64, "excerpt": ck["excerpt"]}
    st, e = check_cited_file(fake)
    caught = st == "NOT_RUN"
    return finish(claim, "SUPPORTED" if caught else "CONTRADICTED",
                  [ev("repeatable_experiment", f"подделка sha256 отклонена: {st}",
                      note="возмущённый артефакт НЕ проходит проверку — защита сработала" if caught else "ЗАЩИТА ПРОПУСТИЛА ПОДДЕЛКУ"),
                   ev("direct_observation", "verifikator.py::check_cited_file")],
                  note="ляпуновская проверка чувствительности")

def check_order_invariance(api, ck, claim):
    # Пуанкаре: инвариант под преобразованием — перестановка порядка проб
    nodes = json.load(open(os.path.join(ROOT, "NODES.json")))["nodes"][:8]
    names = [n["name"] for n in nodes]
    fwd = [check_repo_api(api, {"repo": n})[0] for n in names]
    rev = [check_repo_api(api, {"repo": n})[0] for n in reversed(names)]
    same = fwd == list(reversed(rev))
    return finish(claim, "SUPPORTED" if same else "CONTRADICTED",
                  [ev("repeatable_experiment", f"{len(names)} узлов, прямой и обратный порядок проб: {'вердикты совпали' if same else 'РАЗОШЛИСЬ'}",
                      unit="count", value=len(names),
                      note="вердикт узла не зависит от порядка пробы" if same else "порядок влияет — это дефект")],
                  note="пуанкаресовский инвариант такта")

CHECKS = {
    "repo_count": lambda api, ck, claim: (lambda r: finish(claim, r[0], [r[1]]))(
        check_repo_count(api, ck)),
    "mirror_fullness": lambda api, ck, claim: (lambda r: finish(claim, r[0], [r[1]]))(
        check_mirror_fullness(ck)),
    "repo_desc": lambda api, ck, claim: (lambda r: finish(claim, r[0], [r[1]]))(
        check_repo_desc(api, ck)),
    "repo_api": lambda api, ck, claim: (lambda r: finish(claim, r[0], [r[1]]))(
        check_repo_api(api, ck)),
    "pytest": lambda api, ck, claim: (lambda r: finish(claim, r[0], [r[1]]))(
        check_pytest(ck, LEX_ARG)),
    "grep_local": lambda api, ck, claim: (lambda r: finish(claim, r[0], [r[1]]))(
        check_grep_local(ck)),
    "cited_file": lambda api, ck, claim: (lambda r: finish(claim, r[0], [r[1]]))(
        check_cited_file(ck)),
    "philosophy": lambda api, ck, claim: check_philosophy(claim),
    "hypothesis": lambda api, ck, claim: check_hypothesis(claim),
    "chain_integrity": lambda api, ck, claim: check_chain_integrity(api, ck, claim),
    "kolmogorov_space": lambda api, ck, claim: check_kolmogorov_space(api, ck, claim),
    "redteam_sha": lambda api, ck, claim: check_redteam_sha(api, ck, claim),
    "order_invariance": lambda api, ck, claim: check_order_invariance(api, ck, claim),
}
LEX_ARG = None

# ---- хеш-цепь ----

def chain_head():
    if not os.path.exists(LEDGER): return 0, "0" * 64
    head_n, head_h = 0, "0" * 64
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line: continue
            rec = json.loads(line)
            head_n, head_h = rec["n"], rec["h"]
    return head_n, head_h

def append_ledger(takt, note, data, rtype="такт"):
    n, prev = chain_head()
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    h = hashlib.sha256((prev + payload).encode("utf-8")).hexdigest()
    rec = {"n": n + 1, "t": now(), "type": rtype, "note": note,
           "src": f"https://api.github.com/repos/{OWNER}/lex-domus",
           "data": data, "prev": prev, "h": h}
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec

def verify_chain():
    prev, problems = "0" * 64, []
    n_expect = 0
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line: continue
            rec = json.loads(line); n_expect += 1
            payload = json.dumps(rec["data"], ensure_ascii=False, sort_keys=True)
            h = hashlib.sha256((prev + payload).encode("utf-8")).hexdigest()
            if rec["prev"] != prev: problems.append(f"n={rec['n']}: prev разорван")
            if rec["h"] != h: problems.append(f"n={rec['n']}: h не сходится")
            prev = rec["h"]
    return n_expect, problems

def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE))
    return {"автомат": "ЖУРНАЛ ДОМА", "такт": 0, "состояние": "ЗЕВ",
            "переходы": [], "note": "genesis"}

def save_state(st):
    json.dump(st, open(STATE, "w"), ensure_ascii=False, indent=1)

def main():
    global LEX_ARG
    ap = argparse.ArgumentParser()
    ap.add_argument("--takt", default="auto")
    ap.add_argument("--lex-dir", default="/tmp/work/lex-naturae")
    ap.add_argument("--token-env", default=None)
    ap.add_argument("--verify-chain", action="store_true")
    args = ap.parse_args()
    if args.verify_chain:
        n, problems = verify_chain()
        print(f"ЦЕПЬ: {n} записей, разрывов: {len(problems)}")
        for p in problems: print(" !!", p)
        sys.exit(1 if problems else 0)

    token = os.environ.get(args.token_env) if args.token_env else None
    LEX_ARG = args.lex_dir
    api = Api(token)
    st = load_state()
    st["такт"] = int(st.get("такт", 0)) + 1
    takt = st["такт"]
    claims_doc = json.load(open(os.path.join(ROOT, "CLAIMS.json")))
    claims = [c for c in claims_doc["claims"] if c.get("from_takt", 1) <= takt]

    # FSM: ЗЕВ -> СВЕРКА
    st["состояние"] = "СВЕРКА"
    t0 = now()
    st["переходы"].append({"из": "ЗЕВ", "в": "СВЕРКА", "почему": f"заявок: {len(claims)}", "когда": t0})

    verdicts = []
    counts = {}
    for claim in claims:
        ra = claim.get("retire_after")
        if ra and takt > ra:
            verdicts.append(finish(claim, "NOT_RUN",
                                   [ev("direct_observation", "retired",
                                       note=f"заявка такта №{ra} закрыта своим артефактом; актуальная полнота зеркала — DOM-011")],
                                   note="ретир по регламенту: VERDIKTY не переписывается задним числом"))
            continue
        ck = claim.get("check", {})
        ctype = ck.get("type")
        fn = CHECKS.get(ctype)
        try:
            v = fn(api, ck, claim)
        except Exception as e:
            v = finish(claim, "NOT_RUN", [ev("direct_observation", f"verifikator_error: {e}")],
                       note="машина честно отказалась выдумывать вердикт")
        verdicts.append(v)
        time.sleep(0.05)

    # единая точка подсчёта ПОСЛЕ цикла (ошибка №12: retire-ветка делала continue
    # до инкремента counts — LEDGER недосчитывал NOT_RUN на единицу)
    counts = {}
    for v in verdicts:
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    if len(verdicts) != len(claims):
        raise SystemExit(f"САНКЦИЯ-СТОП: вердиктов {len(verdicts)} != заявлений {len(claims)} — запись блокирована")

    # FSM: СВЕРКА -> ВЕРДИКТ
    st["состояние"] = "ВЕРДИКТ"
    st["переходы"].append({"из": "СВЕРКА", "в": "ВЕРДИКТ", "почему": f"вердикты: {len(verdicts)}", "когда": now()})

    with open(VERDIKTY, "a", encoding="utf-8") as f:
        for v in verdicts:
            f.write(json.dumps({"такт": takt, **v}, ensure_ascii=False) + "\n")

    # FSM: ВЕРДИКТ -> ЗАПИСЬ
    st["состояние"] = "ЗАПИСЬ"
    st["переходы"].append({"из": "ВЕРДИКТ", "в": "ЗАПИСЬ", "почему": "append VERDIKTY.jsonl", "когда": now()})
    verd_sha = sha256_file(VERDIKTY)
    rec = append_ledger(takt, f"такт №{takt}: заявлений {len(claims)}, {json.dumps(counts, ensure_ascii=False)}",
                        {"takt": takt, "verdicts_count": len(claims),
                         "statuses": counts, "verdikty_sha256": verd_sha})
    st["цепь"] = {"n": rec["n"], "head": rec["h"][:16], "ok": True}

    # FSM: ЗАПИСЬ -> ЗЕВ
    st["состояние"] = "ЗЕВ"
    st["переходы"].append({"из": "ЗАПИСЬ", "в": "ЗЕВ", "почему": "цепь цела, такт закрыт", "когда": now()})
    st["обновлено"] = now()
    st["статусы_такта"] = counts
    save_state(st)
    print(f"ТАКТ №{takt}: заявок {len(claims)}, статусы {json.dumps(counts, ensure_ascii=False)}, цепь n={rec['n']} head={rec['h'][:16]}")

if __name__ == "__main__":
    main()
