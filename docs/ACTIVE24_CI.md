# ACTIVE24 CI/CD – požadavky a zamýšlená architektura pro nezávislou revizi

Tento dokument popisuje schválené požadavky a návrhový záměr. Není výsledkem bezpečnostní revize ani potvrzením, že implementace požadavky splňuje. Posuzujte workflow, skripty a testy nezávisle podle zdrojového kódu.

Repozitář: `norman67cz/ultimate-ca-manager`. Hlavní větev `main`, produktová řada ACTIVE24 3.8.3. Rozsah: CI/CD a dokumentace, bez funkčních změn aplikace. Základ snapshotu: `3d2542dd3e2487b967a96d9b8840df33af72743c`. Přesný review commit bude určen až po samostatném schválení jeho vytvoření.

## Schválená rozhodnutí D01–D13

| ID | Požadavek |
|---|---|
| D01 | MODIFY Validate and build ACTIVE24 image: oddělit validaci od publikace; produkční kandidát musí projít povinnou regresí a smoke. Zachovat Active24 tagy a persistentní kompatibilitu. |
| D02 | DISABLE Build & Release ve forku pomocí podmínek; zachovat soubor pro upstream synchronizaci a zabránit distribučním kolizím. |
| D03 | KEEP CLA; zachovat mechanismus při nulové alokaci runneru ve forku. |
| D04 | MODIFY No bot attribution: jednodušší spouštění, minimální oprávnění a robustní kontrola úplného rozsahu commitů. |
| D05 | MODIFY Release Smoke Tests: testovat skutečný ACTIVE24 kandidát; ověřit aplikaci, základní služby a relevantní ACTIVE24 funkce; failure blokuje publikaci. |
| D06 | DISABLE Test Channel — RC Build Sanity ve forku pomocí podmínek, zachovat upstream kompatibilitu. |
| D07 | MODIFY Tests & Quality Checks: odstranit všechny 3 checkout závislosti na dev; oddělit standardní a kompletní regresi, omezit duplicity, zavést vhodné concurrency a zachovat bezpečnostní testy. |
| D08 | Připravit ochranu main: PR, required checks, zákaz force push/delete, řízený nouzový bypass; nevyžadovat druhého nezávislého schvalovatele. Pouze návrh, bez aktivace. |
| D09 | Čtyři úrovně L1–L4 dle následující tabulky. |
| D10 | Produkční publikace vyžaduje validaci, kompletní regresi, build, smoke a ověřenou identitu testovaného image ze stejného SHA; chybějící či nepovolený výsledek ji blokuje. |
| D11 | Vlastní build infrastruktura ODLOŽENA; neinstalovat platformu, self-hosted runnery či služby, nevybírat technologii farmy. |
| D12 | Společné přenosné testovací/build skripty pro Actions a budoucí infrastrukturu; nevytvářet druhou implementaci procesu. |
| D13 | Trvalá projektová dokumentace rozhodnutí, implementace a provozu. Interní posudky se předávají odděleně podle schválení vlastníka. |

## Zamýšlené úrovně L1–L4

| Úroveň | Rozsah | Spouštění / rozpočet |
|---|---|---|
| L1 | Validita Markdown, formát a relevantní odkazy, nezbytné metadata kontroly | Pouze čistě dokumentační změny; cíl 2–5 runner minut. |
| L2 | Lint/typecheck dle konfigurace projektu, standardní backend/frontend testy, build a relevantní bezpečnostní kontroly | Běžné kódové změny; cíl 110–140 runner minut. |
| L3 | Celé L2 + potřebné integrační, bezpečnostní, HA, fault, PostgreSQL, sequential a FIPS regresní scénáře | Povinné před release, pro upstream sync a rizikové změny; ručně podle potřeby. |
| L4 | Produkční Docker build, scan/SBOM, smoke skutečného kandidáta, evidence SHA/digest/výsledků, následná autorizovaná publikace | Kandidát ze stejného commitu jako úspěšná kompletní regrese. |

Rozpočty nejsou důvodem k vynechání nezbytných testů. Workflow, Dockerfile, build skripty, bezpečnostní pravidla a konfigurace aplikace nelze považovat za čistou dokumentaci. Změny autentizace/autorizace, kryptografie/CA, databází a migrací vyžadují L3. Klasifikace musí zohlednit celý diff včetně smazání/přejmenování a při nejistotě nesmí snižovat rozsah.

## Požadované invarianty release

1. Povinné výsledky validace a plné regrese odpovídají přesnému SHA kandidáta.
2. Chybějící, neúspěšný, cancelled nebo neoprávněně skipped povinný test blokuje publikaci.
3. Publikuje se právě otestovaný kandidát; po smoke se nesmí vytvářet nový netestovaný build.
4. Kontrolovat identitu artefaktu při předávání mezi joby, image digest a původ výsledků.
5. Ověřit opakování, souběh, selhání a přerušení procesu i pokusy o použití jiného commitu či jiného workflow runu.
6. Běžné PR nemají publikační tokeny. Nedůvěryhodný kód nesmí získat release secrets.
7. Minimální oprávnění, bezpečné zacházení se vstupy, posouzení pull_request_target a pinning externích Actions.
8. Zachovat `active24-vX.Y.Z`, GHCR image `ghcr.io/norman67cz/ultimate-ca-manager-active24` a existující persistentní data. Nepřepisovat existující release tagy.
9. Produkční publikace a aktivace ochrany větve vyžadují samostatné schválení; pojmenování prostředí v YAML samo není provozní schválení.

## Orientace ve zdrojích

| Soubor | Úloha k posouzení |
|---|---|
| `.github/workflows/tests.yml` | Validace, profily, testovací matice a souhrnný `ACTIVE24 / required`. |
| `.github/workflows/build-active24-image.yml` | Release policy, kompletní regrese, build, scan, smoke, gate, publisher. |
| `.github/workflows/release-smoke.yml` | Reusable smoke kandidáta; oddělení fork/upstream cest. |
| `scripts/ci/active24_ci.py` | Klasifikace, dokumentace, atribuce, policy, gate a identity helpers. |
| `scripts/ci/validate-active24.sh` | Sdílené testovací profily a jednotlivé části. |
| `scripts/ci/build-active24.sh` | Standardní build/export a ověření kandidáta. |
| `scripts/ci/scan-active24.sh` | Scanner/SBOM a bezpečnostní gate. |
| `scripts/ci/smoke-active24.sh` | Izolované SQLite/PostgreSQL a ACTIVE24 kontroly image. |
| `scripts/ci/publish-active24.sh` | Samostatná publikační část. Nespouštět při revizi. |
| `backend/tests/test_active24_ci.py`, `backend/tests/test_workflow_*.py` | Automatizované testy implementace; nepovažovat je za náhradu nezávislé revize. |
| [Návrh rulesetu](testing/active24-main-ruleset.json) | Neaktivní návrh ochrany main. |

Existující pomocné skripty v `scripts/ci` a `scripts/smoke_release.py`, Dockerfile, requirements a frontend lockfile jsou součástí úplného snapshotu. `standard/full` jsou testovací profily; další build/scan/smoke a autorizace publikace musí být posuzovány zvlášť. FIPS a běžný image mají rozdílné build cesty.

## Runtime a přenositelnost

Testy používají Python 3.13, frontend CI Node 24 a npm lockfile; Docker frontend stage je určena Dockerfilem. Vyžadované Python verze a závislosti jsou v requirements; potřebné role, služby a platformy v job definitions. Docker/BuildKit a cílová platforma linux/amd64, PostgreSQL, Helm, SoftHSM, Kerberos/GSSAPI, Redis a Playwright jsou podle testovacího profilu požadavky executoru.

Skripty nesmějí vyžadovat konkrétní hostname, host cestu nebo trvalé služby. Testovat v oddělených workspaces, s dočasnými DB, volumes a credentials, bez produkčního `.env`. Budoucí infrastruktura musí oddělit nedůvěryhodné PR, cache a artefakty od publisheru, řešit správu credentials a retenci; konkrétní platforma a hardwarové dimenzování nejsou zvolené.

## Pokyny nezávislému reviewerovi

Proveďte vlastní kritickou revizi shody s požadavky, release/PR trust boundaries, artefaktů, oprávnění a selhání. Vyhodnoťte všechny workflow a relevantní sdílené skripty, nepoužívejte pouze pozitivní testy. U nálezu uveďte závažnost, konkrétní soubor/řádek, podmínky, důkaz, dopad a návrh řešení. Oddělte doložená fakta od předpokladů a neprovedené testy od PASS.

Závěry jiných reviewerů nejsou součástí tohoto podkladu. Neměňte posuzovaný kód, nespouštějte vzdálené workflow, nepublikujte image/release, neměňte nastavení GitHubu ani produkci. Lokální experimenty provádějte izolovaně a bez skutečných publish operací. Závěrečný posudek oddělte od implementace a jejího produktového release statusu.

[Nezávislá akceptační osnova](ACTIVE24_CI_ACCEPTANCE.md). Předběžné rozhodnutí o commit/push a následné rozhodnutí o merge či produkčním release jsou oddělené schvalovací brány.
