# ACTIVE24 CI/CD – osnova nezávislé akceptace

Tato osnova odděluje očekávané scénáře od skutečně provedených kontrol. Provozní akceptace z 16. 12. 2026 je uvedena níže; neprovedené scénáře tím nezískávají stav PASS. [Požadavky D01–D13 a L1–L4](ACTIVE24_CI.md).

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

Pro každý scénář zaznamenejte PASS / FAIL / BLOCKED / NOT TESTED, commit a prostředí, postup, důkaz a omezení. Testovací release nesmí publikovat produkční image ani přepsat existující tag bez explicitního schválení. Posuzujte také chybu scanneru, chybějící job, neplatný artefakt, odlišný SHA, opakování jobů a souběh. Ochrana main byla samostatně schválena a aktivována; self-hosted infrastruktura zůstává odložena.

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

Scénáře bez konkrétního důkazu níže zůstávají NOT TESTED; lokální testy nenahrazují vzdálenou akceptaci.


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

## Uzavření provozní akceptace CI/CD – 16. 12. 2026

PR #6 byl sloučen jedním squash commitem `b9e93f86550a832ea8f554ae40c0070ee0a7929e`.
Jeho strom odpovídá PR ověřenému [během 49761736115](https://github.com/norman67cz/ultimate-ca-manager/actions/runs/49761736115)
(31/31 úspěšných jobů). Tato evidence se nepřenáší jako výsledek testů jiné verze aplikace.

| Oblast | Výsledek | Důkaz a hranice akceptace |
|---|---|---|
| SEC-02 | ACCEPTED – kompenzační kontrola vlastníka | Výhradní lidský write/admin přístup vlastníka, žádné deploy keys; vlastník nezávisle potvrdil v autentizovaném GUI žádné instalované GitHub Apps pro tento repozitář. Main vyžaduje PR, aktuální základ a `ACTIVE24 / required`, bez force push, smazání a trvalého bypassu. Vlastník kontroluje přesný SHA a CI politiku před schválením environmentu. Nejde o nezávisle vynucovanou politiku mimo repozitář. |
| SEC-05 | PASS v rozsahu provozní akceptace | Environment vyžádal skutečný souhlas norman67cz; administrátorský bypass je vypnutý. Běh čekal před přístupem k secrets a po souhlasu uspěl. Nejde o schválení produkčního release. |
| SEC-06 | PASS v rozsahu provozní akceptace | ACL nezávisle potvrzeny vlastníkem v GUI; existující environment PAT classic ověřil identitu, package-only scopes a úspěšně publikoval manifest pouze do candidates. Bez fallbacku na GITHUB_TOKEN a bez kopírování secrets. Nebyl proveden zápis ani destruktivní negativní test proti produkčnímu balíčku. |

[PAT akceptace 49903624655](https://github.com/norman67cz/ultimate-ca-manager/actions/runs/49903624655), attempt 1,
commit `c52f8766bfb1f606ded038d6b5f3881bbe1c6457`: **SUCCESS** po schválení norman67cz.
Přesný neprodukční Git tag `active24-authcheck-20261216` spustil pouze jednorázový workflow mimo main.
Existující bootstrap OCI manifest byl přenesen pod kandidátní tag `authcheck-49903624655-1`;
digest `sha256:773d666f3613ec9857f23592c471b19726a72745ae266f3f74908d22196f670e` byl potvrzen následným čtením.
PAT i odvozený registry token zůstaly pouze v paměti procesu; neukládaly se do souborů, logů ani artefaktů.

Dočasné environment pravidlo pro přesný authcheck tag bylo po testu odstraněno.
Původní konfigurace byla ověřeně obnovena: pouze tagy `active24-v*`, reviewer norman67cz,
`can_admins_bypass=false`. Oba environment secrets existují, repository secrets jsou prázdné.
Produkční balíček je public, inheritance OFF, Actions access Read, bez dalšího explicitního člena.
Candidates je private, bez propojeného repozitáře a Actions access, norman67cz Admin.
Tyto granular ACL jsou doloženy kontrolou GUI vlastníka; samotná REST metadata je neprokazují.

`ACTIVE24_PUBLICATION_ENABLED=false` zůstává zachováno. Produkční image, main, historické release tagy
ani PR #5 nebyly akceptací změněny. Serverová farma a SEC-13 zůstávají odloženy.
Provozní akceptace těchto kontrol je uzavřena; L3/L4, bezpečnost a schválení konkrétního nového
produktu se posuzují odděleně. Test manifestu nenahrazuje containerd/build/load/save/smoke testy
celého nového kandidáta ani vzdálené negativní scénáře dosud označené NOT TESTED.
