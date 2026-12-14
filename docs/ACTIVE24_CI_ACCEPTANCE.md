# ACTIVE24 CI/CD – osnova nezávislé akceptace

Tato osnova popisuje očekávané chování; neobsahuje výsledky předchozích revizí ani jejich doporučení. Závěry musí nezávisle doplnit reviewer. [Požadavky D01–D13 a L1–L4](ACTIVE24_CI.md).

| ID | Scénář | Očekávaný výsledek |
|---|---|---|
| CI.01 | Čistě dokumentační PR | Pouze L1 a úspěšný souhrnný check. |
| CI.02 | Standardní kódový PR | L2 a všechny jeho povinné kontroly. |
| CI.03 | Změna autentizace | Rozšířená validace L3. |
| CI.04 | Upstream synchronizace | Kompletní regrese L3. |
| CI.05 | Release kandidát | L3 + L4 ze stejného SHA. |
| CI.06 | Selhání regrese | Publikace blokována. |
| CI.07 | Selhání smoke | Publikace blokována. |
| CI.08 | Zrušení povinného jobu | Publikace blokována. |
| CI.09 | Chybějící výsledek | Publikace blokována. |
| CI.10 | Ověření image digest | Publikovaný image odpovídá testovanému kandidátu. |
| CI.11 | Opakovaná aktualizace PR | Funkční concurrency. |
| CI.12 | Neexistující dev | Žádná závislost. |
| CI.13 | Upstream release workflow | Neaktivní pro fork. |
| CI.14 | RC/DEB workflow | Neaktivní pro fork. |
| CI.15 | Required check | Stabilní souhrnný check podle typu změny. |
| CI.16 | Dokumentační PR s required checks | Oprávněně skipped L3 neblokuje PR. |
| CI.17 | Neoprávněná publikace | Zamítnuta. |
| CI.18 | Runner minutes | Změřeno a porovnáno s rozpočty bez vynechání bezpečnostních kontrol. |

Pro každý scénář zaznamenejte PASS / FAIL / BLOCKED / NOT TESTED, commit a prostředí, postup, důkaz a omezení. Testovací release nesmí publikovat produkční image ani přepsat existující tag bez explicitního schválení. Posuzujte také chybu scanneru, chybějící job, neplatný artefakt, odlišný SHA, opakování jobů a souběh. Ochranu main ani self-hosted infrastrukturu během review neaktivujte.

Připravenost CI implementace, výsledky runtime testů, bezpečnost produktu a oprávnění k produkčnímu nasazení uvádějte odděleně. Závěry jiných reviewerů se do této osnovy předem nevkládají.
