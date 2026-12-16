# ACTIVE24 CI/CD – osnova nezávislé akceptace

Tato osnova popisuje očekávané chování; neobsahuje výsledky předchozích revizí ani jejich doporučení. Vzdálené výsledky musí doplnit schválená akceptace; lokální výsledky jsou evidovány odděleně. [Požadavky D01–D13 a L1–L4](ACTIVE24_CI.md).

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

## Doplňující akceptace adaptéru

- Generátor přebírá upstream aplikační příkazy a matice, odmítá neznámé joby a stale výstup.
- Cizí run/attempt/policy SHA a částečný rerun blokují publikaci.
- Chyba scanneru, nulový/neúplný výstup a chybějící Python pokrytí blokují vydání.
- Ověřit containerd image store na skutečném runneru podle postupu níže.
- Ověřit plný publikovaný OCI index, platform manifest, config a zachování attestace.
- Ověřit zamítnutí zápisu do produkčního GHCR balíčku z nepovoleného workflow.
- Ověřit důvěryhodný původ klasifikátoru, gate a spouštěče proti změnám v PR.
- Scanner se správným exit kódem, ale cizím image/lockfile, prázdnou inventurou nebo chybějící DB metadata nesmí projít. Změna reportu nebo candidate.json po zapečetění evidence musí být odmítnuta.
- Neúspěšný staging push nebo nesoulad staging digestu nesmí vyvolat produkční push. Selhání produkčního push musí zachovat očekávanou identitu a stav pro čtecí zotavení.
- Ověřit odmítnutí chybějícího environment credentialu a nepřítomnost GITHUB_TOKEN fallbacku.
- Tag release musí provést atribuci předchozí release..SHA; běh bez rozsahu musí evidovat not_applicable.
- Rozlišit připravenou zdrojovou konfiguraci od aktivních rulesetů, environment ochrany a package ACL. Žádný pojmenovaný status sám neprokazuje důvěryhodné workflow.

Tyto vzdálené scénáře jsou NOT TESTED; lokální testy nenahrazují konfiguraci GitHubu/GHCR ani její akceptaci.


## Cílená vzdálená akceptace dokončení CI/CD

| Oblast | Kontrola | Výchozí stav |
|---|---|---|
| Registry absence | Skutečná runner verze Buildx + GHCR: existující tag odmítnut, chybějící tag potvrzen; 401/403, obecná 404 a nedostupnost blokují. Ověřit připravený staging balíček. | NOT TESTED |
| Python parity | L3: 21 inventářů, přesné verze proti kandidátu; chybějící shard/úplná Kerberos sada, drift verzí, cizí run/attempt/SHA a změněný hash blokují release. L1 inventáře nevyžaduje. | NOT TESTED |
| Owner policy | Kontrola přesného SHA a CI diffu, sole-writer předpokladu, rulesetů a schválení environmentu dle [postupu](ACTIVE24_CI.md). | NOT TESTED |
| GHCR ACL | Nepovolený workflow token nemá write; environment credential není dostupný před schválením. Testovací cíl a oprávnění musí být schváleny před negativním pokusem. | NOT TESTED |
| Containerd store | Níže uvedený preflight na build i publish runneru a průchod skutečného OCI archivu celou cestou bez rebuild. | NOT TESTED |

Containerd preflight provést čtecími příkazy `docker version`, `docker buildx version` a `docker info --format '{{json .DriverStatus}}'`. Výstup musí obsahovat `io.containerd.snapshotter.v1`; samotné označení `overlay2` ani úspěšný jednoduchý Docker build nejsou důkaz. Zaznamenat image/verzi GitHub runneru a Docker/Buildx. Na kandidátu ověřit uchování OCI indexu i attestací přes build/load/save, artifact download, smoke a staging; porovnat root, platform manifest a config digesty s evidencí.

Pokud některý runner používá legacy image store, stav je BLOCKED. Bez samostatného schválení neměnit Docker daemon konfiguraci ai-build ani GitHub runnerů a nepřepínat kontrolu na slabší porovnání image ID. Lokální průchod nenahrazuje tento vzdálený test. Akceptace nesmí sama publikovat produkční image. Podpisy/distribuce provenance a související SEC-13 zůstávají odloženy.
