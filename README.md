<!--ФОРЖ:МУЗА:НАЧАЛО-->
<div align="center">
  <img src="https://cdn.jsdelivr.net/gh/rtynbirf/lex-domus@main/repo-muse.svg" width="100%" alt="Муза lex-domus: мастерская ДОКТРИНА · DOCTRINE, кузня ПОЛИМАТ, раунд 12 · REVE=РЕВО" />
  <br/>
  <img src="https://cdn.jsdelivr.net/gh/rtynbirf/lex-domus@main/forge-divider.svg" width="62%" alt="делитель мастерской ДОКТРИНА · DOCTRINE" />
</div>
<!--ФОРЖ:МУЗА:КОНЕЦ-->

<!--ФОРЖ:ПАСПОРТ:НАЧАЛО-->
<div align="center">
  <img src="revo-page.svg" width="100%" alt="РЕВО-паспорт страницы lex-domus в каноне ORNAMENTAL MYTHO-REALISM: орнаментальная решётка, медальон-миф, строение файлов, лексикон — по фактическому контенту" />
</div>

| ФАЙЛОВ | ПАПОК | КОММИТОВ | ОБНОВЛЕНО | РЕЛИЗОВ |
|---:|---:|---:|---|---:|
| 18 | 3 | 11 | 2026-11-30 | 0 |
<!--ФОРЖ:ПАСПОРТ:КОНЕЦ-->

# lex-domus — ЖУРНАЛ ДОМА

<p align="center"><img src="https://cdn.jsdelivr.net/gh/rtynbirf/lex-domus@main/.github/social-preview.png" alt="lex-domus" width="100%"></p>

**Закон дома, парный к lex-naturae (закон природы).** lex-naturae проверяет *формат* заявлений
(валидатор claim→evidence, v0.7, 71 тест). lex-domus — это *сам корпус* заявлений всего дома
и конечный автомат такта, который гонит каждое заявление через СВЕРКУ и записывает вердикт
в append-only хеш-цепь.

> «Не пытаться программно удостоверять истину, а проверять то, что действительно доступно машинной проверке.» — lex-naturae

## FSM такта

ЗЕВ (заявление замечено) → СВЕРКА (машиноисполнимая проверка) → ВЕРДИКТ → ЗАПИСЬ (хеш-цепь) → ЗЕВ.

Статусы и роды — строго канон lex-naturae v0.7: четыре рода (observation / empirical_hypothesis /
philosophical_principle / institutional_rule); статусы UNKNOWN / NOT_RUN / SUPPORTED / CONTRADICTED /
MIXED; философия не получает эмпирических статусов (lex_naturae.py:402); институции верифицируются
методом document_citation.

## Что проверяет verifikator.py

- `repo_count` — число репо аккаунта по API против заявленного (unit: count)
- `mirror_fullness` — полнота зеркала: множество .git в mirror против множества узлов NODES.json
- `repo_desc` — самоописание узла (hologram: «91 репо вселенной», n=91; пересчёт 2026-12-09)
- `repo_api` — живость узла: GET /repos/rtynbirf/{name} == 200 (флот, 86 проб)
- `pytest` — запуск тестового набора lex-naturae, лог в evidence/pytest_last.log
- `grep_local` — поиск паттерна в клонах (там, где клоны есть; иначе NOT_RUN честно)
- `cited_file` — sha256 документа + дословная выдержка (document_citation)
- `philosophy` / `hypothesis` — вне машинной зоны / испытание не назначено

## Чего НЕ проверяет (осознанные границы)

- Истинность философии (только честная пометка рода)
- Что клоны в Actions доступны (grep_local локален; в CI даёт NOT_RUN)
- Подлинность токенов (UNVERIFIED_SUBMITTER_ASSERTION)
- Семантику за пределами заявленных check-типов

## Запуск

```bash
python3 verifikator.py --takt auto --lex-dir /tmp/work/lex-naturae --token-env GH_TOKEN
python3 verifikator.py --verify-chain     # целостность хеш-цепи LEDGER.jsonl
```

Такт №1 (2026-11-30) — genesis: 96 заявлений, среди них РАССИНХРОН-2 (69→86 узлов),
RAССИНХРОН hologram (64→86), ошибки №1–6 не найдены в репо дома (жили в протоколе диалога) —
этим журналом институционализированы. Ошибка №7 (karta v1: карта заявлена, СВЕРКА не гонялась
автоматом) закрыта самим существованием такта.

## Автомат

cron 04:21 UTC: `.github/workflows/zhurnal-takt.yml` — такт: пробы API, тесты lex-naturae,
вердикты, append LEDGER.jsonl, коммит. Разрыв цепи = САНКЦИЯ (fsm.json).

<!--ФОРЖ:ПОДВАЛ-->
