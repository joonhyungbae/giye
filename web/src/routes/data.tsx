// SPDX-License-Identifier: AGPL-3.0-only
import { createFileRoute } from "@tanstack/react-router";
import { CiteDialog } from "@/components/CiteDialog";
import { absoluteUrl, contactHref, datasetIndexTitle, fieldPeopleEn, pageTitle, site } from "@/config/site";
import { admittedProgrammesEn, admittedProgrammesKo } from "@/lib/frame-population";
import { getDatasetDeposits, getDatasetVersions, getHomeStats } from "@/lib/giye.functions";
import { useLang } from "@/lib/i18n";

export const Route = createFileRoute("/data")({
  loader: async () => ({
    versions: await getDatasetVersions(),
    deposits: await getDatasetDeposits(),
    stats: await getHomeStats(),
  }),
  head: () => ({
    meta: [
      { title: pageTitle("인용 Citation") },
      {
        name: "description",
        content:
          "기예 데이터는 이 웹사이트에서 열람할 수 있습니다. 사이트의 자동화된 수집과 대량 복제는 허용하지 않습니다. 명단 파일을 포함한 데이터셋은 Zenodo에 공개하며, CV에서 뽑은 경력 행은 이용 약정 아래 요청 시 공유합니다. Giye data can be read on this website; automated collection and bulk copying of the site are not permitted. The dataset, with the roster files, is deposited on Zenodo, and career rows drawn from CVs are shared on request under a data-use agreement.",
      },
      { property: "og:title", content: "인용 Citation — 기예 Giye" },
      {
        property: "og:description",
        content: `${fieldPeopleEn(true)} index — versions and citation.`,
      },
      { property: "og:url", content: absoluteUrl("/data") },
    ],
    links: [{ rel: "canonical", href: absoluteUrl("/data") }],
  }),
  component: DataPage,
});

function DataPage() {
  const { versions, deposits, stats } = Route.useLoaderData();
  const { t } = useLang();

  return (
    <div className="wrap py-12 lg:py-20">
      <header className="border-b border-input pb-10">
        <p className="font-mono text-[10px] uppercase text-primary">[ DATA ]</p>
        <div className="mt-5 grid gap-8 lg:grid-cols-[minmax(0,1fr)_22rem] lg:items-end">
          <h1 className="font-mono text-5xl font-bold italic leading-none sm:text-7xl">
            {t("인용과 버전", "Citation and versions")}
          </h1>
          <p className="max-w-xl leading-7 text-muted-foreground">
            {t(
              "기예의 기록은 이 웹사이트에서 읽을 수 있습니다. 사이트를 크롤러·스크립트로 자동 수집하거나 대량 복제·재배포하는 것은 허용하지 않습니다. 명단 파일을 포함한 데이터셋은 Zenodo에 공개합니다",
              "Giye's records can be read on this website. Automated collection of the site by crawlers or scripts, and bulk copying or redistribution of it, are not permitted. The dataset, with the roster files, is deposited on Zenodo",
            )}
            {/* Why: a reader who meets "Zenodo" needs the record it names; the DOI is
                set per deployment (VITE_GIYE_DATASET_DOI) and omitted when unset. */}
            {site.datasetDoi ? (
              <>
                {" (DOI "}
                <a
                  className="underline decoration-input underline-offset-4 hover:decoration-primary"
                  href={`https://doi.org/${site.datasetDoi}`}
                >
                  {site.datasetDoi}
                </a>
                {")"}
              </>
            ) : null}
            {t(
              ". CV에서 뽑은 경력 행이 연구에 필요하면 이용 약정을 맺고 ",
              ". Researchers who need the career rows drawn from CVs can request them under a data-use agreement by writing to ",
            )}
            <a
              className="underline decoration-input underline-offset-4 hover:decoration-primary"
              href={contactHref()}
            >
              {site.contactEmail}
            </a>
            {t(
              "로 요청할 수 있습니다. 인용은 아래 인용 정보를 사용하세요.",
              ". To cite, use the citation below.",
            )}
          </p>
        </div>
      </header>

      <section className="grid gap-8 py-12 lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-24">
        <h2 className="font-mono text-[10px] uppercase text-muted-foreground">
          01 / {t("인용", "Citation")}
        </h2>
        <div>
          <p className="flex flex-wrap gap-3 text-sm">
            <CiteDialog
              title={`기예 Giye — ${datasetIndexTitle()}`}
              author={stats.citation.author}
              version={stats.citation.version}
              released={stats.citation.released_at}
              url={`${site.origin}/data`}
              year={stats.citation.year}
            />
          </p>
          <div className="mt-8 grid max-w-xl grid-cols-2 border-t border-border pt-5 sm:grid-cols-4">
            <p>
              <span className="label-caps block">{t("현재 버전", "Current version")}</span>
              <strong className="mt-1 block font-display text-2xl font-medium">
                v{stats.version}
              </strong>
            </p>
            <p>
              <span className="label-caps block">{t("공개 기록", "Published records")}</span>
              <strong className="mt-1 block font-display text-2xl font-medium">
                {stats.artistCount}
              </strong>
            </p>
            <p>
              <span className="label-caps block">{t("표집틀", "Sampling frame")}</span>
              <strong className="mt-1 block text-base font-medium leading-6">
                {t(
                  admittedProgrammesKo(stats.admittedProgrammes, stats.adjacentStrands),
                  admittedProgrammesEn(stats.admittedProgrammes, stats.adjacentStrands),
                )}
              </strong>
            </p>
            <p>
              <span className="label-caps block">{t("마지막 갱신", "Last refresh")}</span>
              <strong className="mt-1 block font-display text-lg font-medium">
                {stats.lastRefreshedAt ? String(stats.lastRefreshedAt).slice(0, 10) : "—"}
              </strong>
            </p>
          </div>
          <p className="mt-5 text-xs text-muted-foreground">
            {t("공개 기록만 포함됩니다", "Published records only")} · {stats.artistCount}{" "}
            {t("건", "records")}
            {stats.cadence ? (
              <>
                {" · "}
                {t("주간 링크 검사 / 새 회차는 공개 시 수집", "weekly link check / new editions collected on publication")}
              </>
            ) : null}
          </p>
        </div>
      </section>

      <section className="grid gap-8 border-t border-input py-12 lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-24">
        <h2 className="font-mono text-[10px] uppercase text-muted-foreground">
          02 / {t("버전", "Versions")}
        </h2>
        <div className="min-w-0 max-w-full overflow-x-auto">
          {/* Why two lists: a Zenodo version is a fixed deposit with a DOI; the site rows below
              record each change of the website's content. Mixing them would hide which is which. */}
          {deposits.length ? (
            <>
              <h3 className="label-caps mb-2">{t("Zenodo에 공개한 판", "Versions deposited on Zenodo")}</h3>
              <table className="mb-10 w-full min-w-xl text-sm">
                <thead>
                  <tr className="border-b border-border text-left label-caps">
                    <th className="py-2">{t("판", "Version")}</th>
                    <th>{t("공개일", "Published")}</th>
                    <th>DOI</th>
                    <th>{t("파일", "Files")}</th>
                  </tr>
                </thead>
                <tbody>
                  {deposits.map((d) => (
                    <tr key={d.doi} className="border-b border-border transition-colors hover:border-primary">
                      <td className="py-4 font-mono text-primary">{d.version}</td>
                      <td>{d.published_at}</td>
                      <td>
                        <a
                          className="underline decoration-input underline-offset-4 hover:decoration-primary"
                          href={`https://doi.org/${d.doi}`}
                        >
                          {d.doi}
                        </a>
                      </td>
                      <td className="font-mono">{d.files}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <h3 className="label-caps mb-2">{t("사이트 기록", "Website records")}</h3>
            </>
          ) : null}
          <table className="w-full min-w-xl text-sm">
            <thead>
              <tr className="border-b border-border text-left label-caps">
                <th className="py-2">{t("버전", "Version")}</th>
                <th>{t("공개일", "Released")}</th>
                <th>DOI</th>
                <th>{t("건수", "Count")}</th>
              </tr>
            </thead>
            <tbody>
              {versions.map((v) => (
                <tr
                  key={v.id}
                  className="border-b border-border transition-colors hover:border-primary"
                >
                  <td className="py-4 font-mono text-primary">v{v.version}</td>
                  <td>{v.released_at}</td>
                  <td>{v.doi ?? "—"}</td>
                  <td className="font-mono">{v.artist_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {/* Why: one version number covers every rebuild, so readers need the rule
              that tells the rows apart (docs/SNAPSHOT.md, rule V-DAY). */}
          <div className="mt-5 max-w-xl space-y-2 text-xs leading-6 text-muted-foreground">
            <p>
              {t(
                "버전 번호 하나에 여러 줄이 있을 수 있습니다. 공개된 기록이 바뀌면 새 줄이 생기고, 공개일은 그 내용이 처음 공개된 날입니다. 하루에 여러 번 바뀌면 그날의 마지막 내용 한 줄만 남습니다. 건수는 그때 공개된 사람 수이고, 같은 사람의 기록을 합치거나 숨김 요청을 반영하면 줄어들 수 있습니다.",
                "One version number can have several rows. A row is added when the published records change, and its release date is the day that content first appeared. When the records change more than once in a day, only that day's last content is kept. The count is the number of people published at that time; it can fall when two records of one person are merged or a hide request is applied.",
              )}
            </p>
            <p>
              {t(
                "인용에는 버전과 공개일을 함께 적습니다",
                "A citation names the version and the release date",
              )}
              {versions[0] ? ` (v${versions[0].version} of ${versions[0].released_at})` : ""}.{" "}
              {t(
                "위의 마지막 갱신은 사이트를 마지막으로 다시 만든 시각입니다. 그 사이 기록이 바뀌지 않았으면 표에 새 줄이 생기지 않으므로, 마지막 갱신이 최신 공개일보다 늦을 수 있습니다.",
                "The last refresh above is the time the site was last rebuilt. A rebuild with unchanged records adds no row, so the last refresh can be later than the newest release date.",
              )}
            </p>
          </div>
        </div>
      </section>

      <section className="grid gap-8 border-t border-input py-12 lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-24">
        <h2 className="font-mono text-[10px] uppercase text-muted-foreground">
          03 / {t("소리", "Sound")}
        </h2>
        <div className="min-w-0 text-sm leading-7">
          <p>
            {t(
              "첫 화면의 원장 합주는 아카이브의 기록만을 악보로 삼습니다. 연도 고리가 세포, 작가가 목소리, 기록 하나가 반복 한 번입니다. 진행 방식은 테리 라일리의 《In C》(1964)에서 과정만 빌렸고 악보의 음은 쓰지 않았습니다.",
              "The ledger ensemble on the front page reads only the archive: year rings are cells, artists are voices, one record is one repetition. The process is borrowed from Terry Riley's In C (1964); none of its material is used.",
            )}
          </p>
          <p className="mt-3 text-muted-foreground">
            {t("악기 샘플", "Instrument samples")}:{" "}
            <a
              className="underline decoration-input underline-offset-4 hover:decoration-primary"
              href="https://github.com/sgossner/VCSL"
            >
              Versilian Community Sample Library
            </a>{" "}
            ({t("비브라폰·마림바·글로켄슈필, CC0", "vibraphone, marimba, glockenspiel; CC0")}) ·{" "}
            <a
              className="underline decoration-input underline-offset-4 hover:decoration-primary"
              href="https://archive.org/details/SalamanderGrandPianoV3"
            >
              Salamander Grand Piano v3
            </a>{" "}
            {t("(Alexander Holm, CC BY 3.0)", "(Alexander Holm, CC BY 3.0)")}
          </p>
        </div>
      </section>
    </div>
  );
}
