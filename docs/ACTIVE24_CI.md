# ACTIVE24 CI/CD – požadavky a architektura tenkého adaptéru

Tento dokument popisuje schválené požadavky a návrhový záměr. Není výsledkem bezpečnostní revize ani potvrzením, že implementace požadavky splňuje. Posuzujte workflow, skripty a testy nezávisle podle zdrojového kódu.

Repozitář: `norman67cz/ultimate-ca-manager`. Hlavní větev `main`, produktová řada ACTIVE24 3.8.3. Rozsah: CI/CD a dokumentace, bez funkčních změn aplikace. Základ snapshotu: `3d2542dd3e2487b967a96d9b8840df33af72743c`. Historický review snapshot `3810a6fcb8b0a5642321eaaf9b0ca1e8505f0b56` zůstává beze změny. Tato lokální implementace není schválením produkční publikace.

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
| `.github/workflows/tests.yml` | Kanonické upstream testovací joby; ve forku přímé běhy vypínají malé podmínky. |
| `.github/workflows/active24-tests.yml` | Generovaný adaptér L1–L3 a souhrnný `ACTIVE24 / required`; aplikační příkazy a matice přebírá z upstream jobů. |
| `scripts/ci/generate-active24-workflow.py`, `scripts/ci/active24-validation.yml` | Generátor a pouze vlastní řídicí joby. Po upstream synchronizaci regenerovat a zkontrolovat diff. `--check` odmítá zastaralý výstup i neznámou inventuru upstream jobů. |
| `.github/workflows/build-active24-image.yml` | Release policy, kompletní regrese, build, scan, smoke, gate, publisher. |
| `.github/workflows/active24-smoke.yml` | Samostatné reusable smoke kandidáta. Původní `release-smoke.yml` zůstává upstream souborem s fork podmínkou. |
| `scripts/ci/active24_ci.py`, `scripts/ci/active24_oci.py` | Klasifikace, dokumentace, atribuce, gate, run kontext a kontrola OCI grafu bez extrakce taru. |
| `scripts/ci/validate-active24.sh` | Sdílené testovací profily a jednotlivé části. |
| `scripts/ci/build-active24.sh` | Standardní build/export a ověření kandidáta. |
| `scripts/ci/scan-active24.sh`, `scripts/ci/active24_scan.py` | Scanner/SBOM, kontrola identity, pokrytí a integrity bezpečnostní evidence. |
| `scripts/ci/smoke-active24.sh` | Izolované SQLite/PostgreSQL a ACTIVE24 kontroly image. |
| `scripts/ci/publish-active24.sh` | Samostatná publikační část. Nespouštět při revizi. |
| `backend/tests/test_active24_ci.py`, `backend/tests/test_workflow_*.py` | Automatizované testy implementace; nepovažovat je za náhradu nezávislé revize. |
| [Návrh rulesetu](testing/active24-main-ruleset.json) | Neaktivní návrh ochrany main. |

Existující pomocné skripty v `scripts/ci` a `scripts/smoke_release.py`, Dockerfile, requirements a frontend lockfile jsou součástí úplného snapshotu. `standard/full` jsou testovací profily; další build/scan/smoke a autorizace publikace musí být posuzovány zvlášť. FIPS a běžný image mají rozdílné build cesty.

## Runtime a přenositelnost

Testy používají Python 3.13, frontend CI Node 24 a npm lockfile; Docker frontend stage je určena Dockerfilem. Vyžadované Python verze a závislosti jsou v requirements; potřebné role, služby a platformy v job definitions. Docker/BuildKit a cílová platforma linux/amd64, PostgreSQL, Helm, SoftHSM, Kerberos/GSSAPI, Redis a Playwright jsou podle testovacího profilu požadavky executoru.

Skripty nesmějí vyžadovat konkrétní hostname, host cestu nebo trvalé služby. Testovat v oddělených workspaces, s dočasnými DB, volumes a credentials, bez produkčního `.env`. Budoucí infrastruktura musí oddělit nedůvěryhodné PR, cache a artefakty od publisheru, řešit správu credentials a retenci; konkrétní platforma a hardwarové dimenzování nejsou zvolené.

## Kontrakt kandidáta a zbývající provozní předpoklady

- Schéma evidence 2 obsahuje source SHA, repository, workflow SHA, run ID a attempt. Částečné reruny nejsou publikační cesta; začít nový kompletní run. Gate i publisher odmítají cizí kontext.
- Rozlišovat root/index digest, platform manifest digest, config digest, daemon ID a checksum archivu. Před publikací ověřit celý OCI graf, rootfs a štítky; po publikaci přesný root digest. Plný index i BuildKit attestace zůstávají zachovány.
- Nejprve se kandidát přenese do samostatného neprodukčního balíčku `ultimate-ca-manager-active24-candidates` pod `run-RUN_ID-ATTEMPT`. Po ověření jeho registry digestů se stejný lokální OCI graf přenese do produkčního balíčku pod jediným `active24-vX.Y.Z`; automatický SHA alias se nepíše. Oba cíle odmítají přepsání existujícího tagu. Git tag a main se znovu dereferencují po stagingu před produkčním zápisem. Nejistý výsledek síťové operace vyžaduje čtecí ověření, nikoliv automatické přepsání či mazání.
- Kandidát se sestavuje bez importu/exportu sdílené cache, s `--pull --no-cache`, čistým stromem a dočasným Buildx builderem. OCI export vyžaduje Docker containerd image store; skript nekompatibilní runtime odmítne před buildem. Lokálně ověřen Docker 29.9.2; vzdálená akceptace ještě neproběhla.
- Security gate zahrnuje frontend lockfile včetně dev závislostí a runtime OS/Python balíčky. HIGH/CRITICAL včetně neopravitelných nálezů blokují vydání. Chyba scanneru, chybějící/cizí report, prázdné inventury nebo nedostatečné pokrytí nejsou PASS. DB se stáhne jednou a všechny scany používají tutéž kopii bez aktualizace. JSON metadata zaznamenají verzi scanneru a verzi/časy DB. Security evidence váže hashe reportů a SBOM na candidate.json, archiv, lockfile a run kontext; její hash předává úspěšný candidate job a vyžaduje jej gate i publisher. Konfigurace Trivy v repozitáři ani zděděné filtry `TRIVY_*` nejsou release politikou.
- Tato zdrojová implementace sama nezajišťuje důvěryhodnost editovatelné PR politiky ani výhradní přístup do produkčního GHCR balíčku. Tyto hranice vyžadují samostatně schválenou konfiguraci a vzdálenou akceptaci. Publikační přepínač zůstává vypnutý.
- Pro tento fork se nepoužívají žádné ze tří upstream scheduled `dev` checkoutů: upstream workflow je podmínkami vypnutý a generátor všechny checkouty nahrazuje přesným vybraným SHA. Upstream soubor si zachovává vlastní chování pro originální projekt.

[Pravidelná upstream synchronizace a patch inventory](ACTIVE24_UPSTREAM_SYNC.md). [Akceptační osnova](ACTIVE24_CI_ACCEPTANCE.md). Připravenost implementace, nezávislá bezpečnostní revize a povolení produkčního vydání jsou oddělené kroky.

## Provoz publisheru a zotavení

Publisher má pouze `contents: read` pro GitHub token. Login používá výhradně environment secrets `ACTIVE24_GHCR_USER` a `ACTIVE24_GHCR_TOKEN`; nemá fallback na `GITHUB_TOKEN`. Před prvním použitím musí vlastník samostatně schválit a založit chráněný environment `active24-production`, oba registry balíčky a odpovídající minimální ACL. Běžným repository Actions odebrat write přístup k produkčnímu i staging balíčku a zkontrolovat dědění oprávnění. Přístup do stagingu nesmí sám opravňovat k produkčnímu release.

GitHub dokumentuje pro samostatnou GHCR autentizaci PAT classic s `write:packages`; fine-grained PAT ani GitHub App token zde nepovažovat za ověřenou náhradu. Credential nesmí být repository secret dostupný jiným jobům. Žádný credential tato implementace nevytváří. [GHCR autentizace](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-to-the-container-registry).

`publication-state.json` zaznamenává před každou mutací stav `staging_started`, po ověření `staging_verified`, před produkčním push `production_started` a po jeho ověření `completed`. Obsahuje očekávaný root digest, oba cíle a run kontext. `staging-verification.json` a `publication.json` obsahují ověřené identity. Evidence se ukládá i při selhání jobu; násilné ukončení runneru může zabránit jejímu uploadu.

Při selhání zastavit automatické opakování. Bez zápisu přečíst oba registry tagy a porovnat je s očekávaným OCI rootem z původní evidence:

- Pouze staging existuje a odpovídá: produkce se nepovažuje za publikovanou; další úplný run vyžaduje schválený release postup. Starý staging zůstává auditním podkladem do schváleného úklidu.
- Produkční tag existuje a odpovídá: push mohl uspět i přes síťovou chybu. Zaznamenat stav a po schválení dokončit akceptaci; nepřepisovat tag a nevytvářet nový build jako náhradu důkazů.
- Produkční tag neodpovídá, nebo nelze identitu ověřit: bezpečnostní incident, publikace zůstává blokována. Nic automaticky nemažte ani nepřetagovávejte.

Registry operace nejsou transakce. Kontrola existence neodstraňuje závod s jiným writerem; výhradní publikační oprávnění a chráněné Git tagy musí vynutit externí konfigurace.

## Atribuce, concurrency a auditní evidence

PR kontroluje celý `base..head`; tag release včetně ručního spuštění na tagu kontroluje rozsah od předchozího dosažitelného stabilního Active24 tagu k release SHA. Chybějící historie blokuje kontrolu, nejde o implicitní PASS. Ruční běh větve a schedule ukládají `not_applicable`, protože nemají PR/release rozsah. Změny CSRF, 2FA, AccountPage, DNS providerů a známých dokumentů čtených upstream bezpečnostními testy používají L3; obyčejná prose zůstává L1.

Release concurrency `active24-release` má `cancel-in-progress: false`: chrání běžící run, ale není FIFO fronta. GitHub udržuje nejvýše jeden čekající run a další požadavek jej může nahradit. Zrušený run není zdroj použitelných release důkazů; neprovádět částečný rerun. [GitHub concurrency](https://docs.github.com/en/actions/using-jobs/using-concurrency).

Velký kandidátní archiv má retenci 14 dní; release scan/gate/publikační evidence a atribuce 90 dní, s omezeními platformy. Před vypršením uchovat schválenou release evidenci mimo dočasné Actions artefakty. BuildKit provenance, runtime Python inventory a SBOM evidují skutečné vstupy/výsledek; neprokazují shodu samostatně resolvovaných regresních závislostí. Úplná determinističnost Python/base image vstupů zůstává upstream úlohou, případné dočasné řešení vyžaduje samostatné rozhodnutí. K podpisu digestu a trvalému připojení provenance/SBOM k image je připravena samostatná distribuční etapa; bez schválení nezavádět další signing oprávnění ani služby.
