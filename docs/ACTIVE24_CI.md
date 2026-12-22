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

D06.07 umožňuje výjimku jen pro SHA individuálně schválené vlastníkem. Git musí potvrdit, že daný commit je dosažitelný z přesně určeného upstream release commitu. Použité výjimky zaznamenávají kontroly PR i release do `attribution.json`.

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
| `.github/workflows/active24-decision.yml`, `scripts/ci/active24_approval.py` | Příjem veřejného rozhodovacího JSON po skenu a ověření neměnného artefaktu podle autentizovaného krátkého komentáře. |
| `.github/workflows/active24-smoke.yml` | Samostatné reusable smoke kandidáta. Původní `release-smoke.yml` zůstává upstream souborem s fork podmínkou. |
| `scripts/ci/active24_ci.py`, `scripts/ci/active24_oci.py` | Klasifikace, dokumentace, atribuce, gate, run kontext a kontrola OCI grafu bez extrakce taru. |
| `scripts/ci/validate-active24.sh` | Sdílené testovací profily a jednotlivé části. |
| `scripts/ci/build-active24.sh` | Standardní build/export a ověření kandidáta. |
| `scripts/ci/scan-active24.sh`, `scripts/ci/active24_scan.py` | Scanner/SBOM, kontrola identity, pokrytí a integrity bezpečnostní evidence. |
| `scripts/ci/smoke-active24.sh` | Izolované SQLite/PostgreSQL a ACTIVE24 kontroly image. |
| `scripts/ci/active24_python.py` | Inventáře regresních Python prostředí a kontrola verzí proti skutečnému runtime kandidáta. |
| `scripts/ci/active24_registry.py` | Potvrzení absence tagu; samotná obecná odpověď Buildx 404 nestačí. |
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
- Security gate zahrnuje frontend lockfile včetně dev závislostí a runtime OS/Python balíčky. Úplný report zůstává beze změny; rozhodnutí se řídí [politikou původu nálezů](ACTIVE24_RELEASE_RISK_POLICY.md). Běžné externí HIGH neblokují, CRITICAL vyžadují individuální posouzení vlastníka. Chyba scanneru, chybějící/cizí report, prázdné inventury nebo nedostatečné pokrytí nejsou PASS. DB se stáhne jednou a všechny scany používají tutéž kopii bez aktualizace. JSON metadata zaznamenají verzi scanneru a verzi/časy DB. Security evidence váže hashe reportů a SBOM na candidate.json, archiv, lockfile a run kontext; její hash předává úspěšný candidate job a vyžaduje jej gate i publisher. Konfigurace Trivy v repozitáři ani zděděné filtry `TRIVY_*` nejsou release politikou.
- Tato zdrojová implementace sama nezajišťuje důvěryhodnost editovatelné PR politiky ani výhradní přístup do produkčního GHCR balíčku. Tyto hranice vyžadují samostatně schválenou konfiguraci a vzdálenou akceptaci. Publikační přepínač zůstává vypnutý.
- Pro tento fork se nepoužívají žádné ze tří upstream scheduled `dev` checkoutů: upstream workflow je podmínkami vypnutý a generátor všechny checkouty nahrazuje přesným vybraným SHA. Upstream soubor si zachovává vlastní chování pro originální projekt.

[Pravidelná upstream synchronizace a patch inventory](ACTIVE24_UPSTREAM_SYNC.md). [Akceptační osnova](ACTIVE24_CI_ACCEPTANCE.md). Připravenost implementace, nezávislá bezpečnostní revize a povolení produkčního vydání jsou oddělené kroky.

## Provoz publisheru a zotavení

Publisher má pro GitHub token pouze `contents: read` a `actions: read`. Login používá výhradně environment secrets `ACTIVE24_GHCR_USER` a `ACTIVE24_GHCR_TOKEN`; nemá fallback na `GITHUB_TOKEN`. Před prvním použitím musí vlastník samostatně schválit a založit chráněný environment `active24-production`, oba registry balíčky a odpovídající minimální ACL. Běžným repository Actions odebrat write přístup k produkčnímu i staging balíčku a zkontrolovat dědění oprávnění. Přístup do stagingu nesmí sám opravňovat k produkčnímu release.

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

Velký kandidátní archiv má retenci 14 dní; release scan/gate/publikační evidence a atribuce 90 dní, s omezeními platformy. Publikační artefakt `publication-evidence-<run>-<attempt>` obsahuje ověřený `release-decisions.json` v původních bajtech, autentizovaný schvalovací odkaz v `risk-review.json`, výsledek risk policy a dostupné doklady zápisu do registry. Příjmový artefakt rozhodnutí má retenci 30 dní. Před vypršením 90denní retence stáhnout publikační, scan a gate artefakty téhož běhu do auditního archivu vlastníka a porovnat SHA-256 dokumentu se schvalovacím komentářem. Podrobné interní analýzy a provozní informace patří do samostatné soukromé evidence. BuildKit provenance, runtime Python inventory a SBOM evidují skutečné vstupy/výsledek. Povinná kontrola níže navíc porovnává skutečně instalované Python verze; shoda verzí neprokazuje bitovou reprodukovatelnost, shodu wheelů, nativního ABI, OS knihoven ani základního image. Tyto rozdíly nadále pokrývají samostatné build, scan a smoke kontroly; deterministické zamčení upstream závislostí nepřebíráme. K podpisu digestu a trvalému připojení provenance/SBOM k image je připravena samostatná distribuční etapa; bez schválení nezavádět další signing oprávnění ani služby.


## Shoda regresních a runtime Python závislostí

Autoritou je `runtime-python.json` z `/opt/ucm/venv/bin/python` skutečného kandidáta, nikoli odhad z requirements. Každý níže uvedený úspěšný job ukládá inventář svého testovacího interpreteru po testech. Generátor odvodí očekávané sloty z upstream matice; současné L3 vyžaduje všech 21 inventářů, L2 šest. Změnu neznámé struktury matice generátor odmítne.

| Autoritativní job | Profil | L3 sloty | Požadavek |
|---|---|---:|---|
| `test-optional-backends` | full | 1 | Úplná runtime sada včetně Kerberos extras a jejich tranzitivních závislostí. |
| `test-backend` | base | 2 | Všechny runtime balíčky kromě nepřítomných Kerberos extras níže. |
| `test-backend-faults` | base | 7 | Stejný požadavek pro každý fault shard. |
| `test-backend-sequential` | base | 1 | Stejný požadavek; testovací doplňky mohou být navíc. |
| `test-backend-postgres` | base | 2 | Oba upstream testovací profily. |
| `test-backend-postgres-app` | base | 3 | Každý aplikační PostgreSQL shard. |
| `test-ha-bench` | base | 4 | Každý HA shard. |
| `test-e2e` | base | 1 | Python prostředí serveru browser testů. |

Base profil z upstreamu neinstaluje `pyspnego[kerberos]`: smí proto postrádat jen `gssapi`, `krb5` a `decorator`. Pokud je má, musejí také mít stejnou verzi. Jakákoli nová chybějící tranzitivní závislost vyžaduje posouzení změny upstream profilu; nedochází k automatickému rozšiřování této množiny. Nejde o výjimku ze security scanu. Full profil nesmí postrádat žádný runtime balíček. Inventáře obsahují i `pip`, `setuptools` a `wheel`; jejich instalaci adaptér sjednocuje s existujícím Dockerfile příkazem `pip install --upgrade pip setuptools wheel`, bez nových pinů. Testovací balíčky navíc nejsou požadovány v produkčním image.

Helm, frontend, lint a scanner nejsou autoritativní aplikační runtime prostředí. FIPS sestavení má jiný účel a nativní závislosti; není důkazem parity běžného produkčního image. Jeho původní povinné testy zůstávají zachovány.

Souhrnný check vyžaduje přesnou sadu inventářů a sváže je s SHA, workflow SHA, run ID, attempt a slotem matice ve `validation.json`. Jeho hash předává regression job. Candidate job ověří hash, kontext, úplnost, úspěch L3 a verze proti inventáři svázanému s `candidate.json`; stejný hash vyžaduje release gate a kontrolu před zápisem opakuje publisher. Chybějící nebo změněná evidence, nesoulad verzí či cizí kontext blokují publikaci. L1 nevyžaduje aplikační inventáře. Není přidán ručně udržovaný lockfile a upstream requirements se nemění. Při legitimním driftu resolveru zahájit nový úplný běh, nikoli opravit evidenci nebo přeskočit gate.

## Praktická konfigurace GitHubu a GHCR vlastníkem

Provozní konfigurace a cílená akceptace SEC-02/05/06 byly dokončeny 16. 12. 2026; přesný rozsah a důkazy uvádí [akceptační záznam](ACTIVE24_CI_ACCEPTANCE.md#uzavření-provozní-akceptace-cicd--16-12-2026). Následující postup slouží k obnově a pravidelné kontrole. `ACTIVE24_PUBLICATION_ENABLED` zůstává vypnuté do závěrečné akceptace konkrétního release.

1. **Přístupy:** v nastavení repozitáře na GitHubu (Settings) otevřít sekce Collaborators, Deploy keys a Integrations a ověřit, že write/admin má výhradně vlastník; žádný další uživatel, bot, App ani zapisovatelný deploy key. Prověřit existující tokeny. Actions token má výchozí read-only oprávnění. Přístup k release credentialu mají pouze chráněné environment secrets.
2. **Main:** na GitHubu otevřít nastavení repozitáře (Settings), poté sekci Rules a v ní Rulesets; vyjít z [neaktivního návrhu](testing/active24-main-ruleset.json). Po ověření skutečného názvu checku aktivovat pravidla pro `main`: PR, `ACTIVE24 / required` od GitHub Actions, aktuální základ větve, vyřešené diskuse, zákaz force push a smazání; počet povinných nezávislých PR approvals 0. Bez trvalého administrátorského bypassu. Nouzovou změnu pravidel vlastník předem schválí a zaznamená, poté obnoví ochranu a provede novou validaci.
3. **Release tagy:** pravidla pro `active24-v*` zakazují aktualizaci a smazání bez bypassu. Samostatné pravidlo omezení vytváření tagů dovolí vytvoření pouze vlastníkovi; výjimka pro vytvoření nesmí obcházet zákaz změny existujících tagů. Release tag musí odpovídat přesnému schválenému SHA aktuální main.
4. **Environment:** vytvořit `active24-production`; required reviewer = vlastník, povolit pouze tagy `active24-v*`, zakázat bypass protection rules administrátorem. V modelu jediného vlastníka ponechat `Prevent self-review` vypnuté: vlastník může schválit vlastní spuštění, nejde o nezávislé schválení druhým člověkem. Založit pouze environment secrets `ACTIVE24_GHCR_USER` a `ACTIVE24_GHCR_TOKEN` s expirací/rotací; žádnou kopii v repository/organization secrets. Schvalovat až po kontrole přesného SHA a důkazů níže.
5. **Oba GHCR balíčky:** v Package settings u produkčního i `ultimate-ca-manager-active24-candidates` vypnout dědění oprávnění z repozitáře, odebrat nepotřebný write/admin a prověřit Manage Actions access. Běžnému repository `GITHUB_TOKEN` nesmí být umožněn zápis; samotné `permissions: read` ve workflow nestačí. Ponechat jen potřebné čtení. Oddělený PAT classic s `write:packages` a minimálními dalšími scopes používá environment publisher; nepřidávat `delete:packages` ani automaticky `repo`. PAT classic není omezen na jedno workflow a může zasahovat další balíčky svého vlastníka; evidovat jeho dosah a chránit jej jako publikační credential. GitHub App/fine-grained PAT nepovažovat za ověřenou GHCR náhradu. [Přístupy a dědění GHCR](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility).
6. **Provisioning a ověření:** oba balíčky musejí již existovat s čitelným seznamem tagů (staging bootstrap vyžaduje samostatné schválení). Absence konkrétního tagu se ověřuje přesným výsledkem Buildx a autentizovaným registry API: čitelný seznam tagů, následně HTTP 404 s pouze `MANIFEST_UNKNOWN`. Chybějící balíček, 401/403, obecná/HTML 404, redirect, síťová chyba nebo neznámý výstup blokují publikaci. Ověřit tuto cestu na GHCR v oddělené schválené akceptaci. Pro negativní ACL test nepoužívat produkční tag ani nespoléhat na to, že hypoteticky zakázaný push skutečně selže; nejprve ověřit oprávnění a použít schválený neprodukční cíl se stejnými ACL.

Veřejný repozitář může použít branch/tag rulesets a environment s required reviewer i na současném GitHub Free. Skutečný tarif účtu zde není zjišťován; nejde o potvrzení funkcí legacy tarifů či soukromých repozitářů. Zdrojově řízený required check nepředstavuje nezávisle vynucenou validační politiku. Silnější organizační pravidla nebo externí validátor by vyžadovaly samostatné posouzení tarifu/infrastruktury; nyní je nezavádíme. [Dostupnost rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets), [environment a schvalování](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).

### Ruční kontrola CI politiky před schválením environmentu

Dočasná kompenzační kontrola je přijatelná pouze při výhradním write/admin přístupu vlastníka, účinné ochraně main/tagů, chráněném environmentu a uzavřených GHCR ACL. Neprokazuje nezávislost politiky od vlastníka. Pokud kterýkoli předpoklad přestane platit, zastavit publikaci a znovu posoudit model důvěry.

- Otevřít **neměnný commit SHA** release a celý diff od poslední schválené politiky; zkontrolovat workflow, generátor, `scripts/ci`, Dockerfile, vstupy závislostí a testy těchto kontrol. Posoudit změny permissions, triggers, `if/needs`, klasifikátoru, rozsahu L3, scanneru, artefaktů a publikační cesty. Neřídit se pouze zeleným názvem checku.
- Ověřit main SHA = dereferencovaný tag SHA = regression/build/smoke source SHA; run/attempt/workflow SHA se shodují, attempt je 1. Všechny povinné výsledky i Python inventáře jsou přítomné, scan nezakrývá HIGH/CRITICAL, testovaný OCI root a archiv odpovídají kandidátu. Žádné částečné reruny ani pozdější rebuild.
- Zkontrolovat aktuální rulesets, environment reviewer a ACL, nepřítomnost dalších writerů a otevřené publikační operace; před schválením nechat znovu ověřit tag/main. Změna SHA ruší předchozí souhlas.
- Souhlas vlastníka zaznamenat u environment deploymentu s přesným SHA, run ID/attempt, OCI root digestem, odkazem na evidenci a datem. Uchovat soukromou evidenci kontroly a konfigurace; credentials ani neveřejné reporty nezapisovat do veřejného PR.

## Posouzení zranitelností bez dostupné opravy

Platí [politika schválená vlastníkem 18. 12. 2026](ACTIVE24_RELEASE_RISK_POLICY.md): rozlišuje externí komponenty, upstream UCM a vlastní změny Active24. Běžné externí HIGH se evidují včetně dostupnosti opravy a nevyžadují jednotlivé výjimky. CRITICAL vyžadují individuální posouzení; prokazatelná exploatovatelnost nebo nedostatečné důkazy blokují. Korekce chybné detekce není akceptace skutečného rizika. Neopravitelnost sama není false positive.

Collector zachová všechny severity a nezměněné reporty. Technický gate ověří úplnost, čerstvost a integritu; závěrečná bezpečnostní kontrola běží v existujícím chráněném publisheru před loginem a zápisem, s autentizovaným krátkým odkazem a kontrolním součtem rozhodovacího artefaktu v komentáři vlastníka u environment approval. Před produkčním zápisem znovu ověří expiraci. Čtení historie schválení vyžaduje jen `actions: read`; publikační PAT zůstává pouze v existujícím environmentu. Rehearsal bez publikace nepředstavuje schválení rizika.

Akceptace CVE-2026-60002 pro zamýšlené vydání 3.9 byla schválena vlastníkem; [release notes](ACTIVE24_3_9_RELEASE_NOTES.md) obsahují schválenou výstrahu. Před publikací musí být evidována pro přesný digest, komponentu/verzi a aktuální scan, nejvýše na 14 dní. Produkční publikace zůstává deaktivována. Podrobná interní hodnocení ani provozní předpoklady konkrétní instalace se nezveřejňují.

### Dopad na tag Active24 3.9.0

Existující `active24-v3.9.0` ukazuje na commit s původním přenosem plného
komentáře. Zůstává jako historický tag neúspěšného pokusu. Nový pokus se stejným
tagem by používal staré workflow a po změně main by neprošel ani kontrolou SHA.
Po integraci a samostatném souhlasu s vydáním použít schválený tag
`active24-v3.9.1` nad aktuálním schváleným main. Nový úplný
běh potřebuje nový scan, vlastní rozhodovací artefakt a nové schválení vlastníkem.
Dřívější akceptace a její expirace se automaticky nepřenášejí ani neprodlužují.
