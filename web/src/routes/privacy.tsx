// SPDX-License-Identifier: AGPL-3.0-only
import type { ReactNode } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";
import { absoluteUrl, contactHref, pageTitle, site } from "@/config/site";
import { useLang } from "@/lib/i18n";

/* Privacy policy, rewritten in full on 2026-12-14 (author decision). The section order follows the
   author's list: controller, purposes, items, sources, legal basis, retention, third parties,
   processors and processing outside Korea, public pages, rights, dataset, effective date. The
   home-payload and request-limit sections stay next to the dataset section, because they describe
   what the site sends. C17-1: the inferred base country is no longer shown or sent (lib/giye.data.ts). */

export const Route = createFileRoute("/privacy")({
  head: () => ({
    meta: [
      { title: pageTitle("개인정보 처리방침 Privacy") },
      {
        name: "description",
        content:
          "기예 개인정보 처리방침: 개인정보처리자, 처리 목적, 처리 항목, 수집 출처, 처리 근거, 보유 기간과 파기, 제3자 제공, 처리 위탁과 국외 처리, 정보주체의 권리와 요청 방법, 데이터셋, 시행일. Giye privacy policy: controller, purposes, items, sources, legal basis, retention and destruction, provision to third parties, processors and processing outside Korea, your rights and how to make a request, the dataset, effective date.",
      },
      {
        property: "og:title",
        content: "개인정보 처리방침 Privacy — 기예 Giye",
      },
      {
        property: "og:description",
        content: "Privacy policy of the Giye archive.",
      },
      { property: "og:url", content: absoluteUrl("/privacy") },
    ],
    links: [{ rel: "canonical", href: absoluteUrl("/privacy") }],
  }),
  component: PrivacyPage,
});

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="text-xl">{title}</h2>
      {children}
    </section>
  );
}

function PrivacyPage() {
  const { t } = useLang();
  const contact = (
    <a href={contactHref()} className="text-accent">
      {site.contactEmail}
    </a>
  );
  const requestLink = (
    <Link to="/request" className="text-accent">
      /request
    </Link>
  );
  const ext = (href: string, label: string) => (
    <a href={href} className="text-accent" target="_blank" rel="noreferrer">
      {label}
    </a>
  );
  return (
    <div className="wrap max-w-3xl py-12">
      <h1 className="text-3xl">{t("개인정보 처리방침", "Privacy policy")}</h1>
      <div className="mt-8 space-y-8 leading-8">
        <Section title={t("개인정보처리자", "Controller")}>
          <p className="mt-3">
            {t(
              "기예는 배준형(Joonhyung Bae)이 개인 연구 프로젝트로 운영합니다. 배준형이 개인정보처리자이자 개인정보 보호책임자입니다. 연락 주소는 ",
              "Giye is run by Joonhyung Bae (배준형) as a personal research project. Joonhyung Bae is the controller of the personal information in Giye and its privacy officer. The contact address is ",
            )}
            {contact}
            {t(
              "입니다. KAIST는 배준형의 소속 기관이며 이 기록부의 개인정보를 처리하지 않습니다.",
              ". KAIST is the author's affiliation and does not process the register.",
            )}
          </p>
        </Section>

        <Section title={t("처리 목적", "Purposes")}>
          <p className="mt-3">
            {t(
              `기예는 두 가지 목적으로 개인정보를 처리합니다. 하나는 비영리 연구를 위해 한국 ${site.fieldKo} 분야의 공개 기록부를 운영하는 일이고, 다른 하나는 수정·삭제·열람 요청에 답하는 일입니다.`,
              `Giye processes personal information for two purposes: to run a public register of the ${site.fieldEn} field for non-commercial research, and to answer requests to correct a record, to withdraw it, or to see the data held about a person.`,
            )}
          </p>
        </Section>

        <Section title={t("처리 항목", "Items processed")}>
          <p className="mt-3">
            {t(
              "처리 항목은 층별로 다음과 같습니다.",
              "The items, layer by layer:",
            )}
          </p>
          <ul className="mt-3 list-disc space-y-2 pl-5">
            <li>
              {t(
                "명단 사실: 이름, 참여한 프로그램과 회차, 출처 주소, 수집일.",
                "Roster facts: name, programme edition, source address, collection date.",
              )}
            </li>
            <li>
              {t(
                "CV 활동 기록: 연도, 제목, 장소, 유형, 출처.",
                "CV activity lines: year, title, venue, kind, source.",
              )}
            </li>
            <li>
              {t(
                "CV 배경 기록: 학력, 경력, 강의·교육, 언론. 그 사람의 페이지에만 나오며, 활동 목록과 배포 파일에서는 빠집니다.",
                "CV background lines: education, employment, teaching, press. They are shown on the person's own page and left out of activity lists and of released files.",
              )}
            </li>
            <li>
              {t(
                "규칙으로 끌어낸 값: 출생 연도(그 사람의 CV 첫머리에 출생 문구로 적힌 연도가 하나뿐일 때만, 출처 링크와 함께), 활동 시작 연도(가장 이른 공개 기록), 매체 태그(규칙 M1로 기록에서 정한 분류).",
                "Values derived by rule: birth year (only when the opening of the person's own CV states exactly one, with a link to it) the year active since (the earliest public record), and medium tags (assigned from the records by rule M1).",
              )}
            </li>
            <li>
              {t(
                "요청자 정보: /request로 보낸 이메일 주소와 메시지, 그리고 양식에 적은 이름과 웹사이트·CV·SNS 주소.",
                "Requester data: the e-mail address and message sent through /request, and the name and website, CV or social media address entered in the form.",
              )}
            </li>
          </ul>
        </Section>

        <Section title={t("수집 출처", "Sources")}>
          <p className="mt-3">
            {t(
              "기예가 읽는 출처는 세 가지입니다. 프로그램·주최 기관·언론이 공개한 명단, 본인이 자기 웹사이트에 공개했거나 작가를 소개하는 갤러리·기관이 공개한 CV, /request로 받은 메시지입니다. 수집은 각 호스트의 robots.txt를 따르고, 이용약관이 수집을 금지하는 플랫폼은 건너뜁니다. 수집을 막은 호스트의 명단은 공고와 보도 같은 다른 공개 기록을 보고 손으로 옮겨 적었습니다.",
              "Giye reads three kinds of source: rosters published by programmes, organisers and the press; CVs published online by the people themselves or by a gallery or institution that presents them; and messages sent through /request. Collection follows each host's robots.txt and skips platforms whose terms forbid collection. Rosters on hosts that disallow collection were transcribed by hand from other public records such as announcements and press.",
            )}
          </p>
        </Section>

        <Section title={t("처리 근거", "Legal basis")}>
          <p className="mt-3">
            {t(
              "프로그램·주최 기관·언론이나 본인, 또는 그 사람을 소개하는 갤러리·기관이 공개한 정보는, 그 공개에서 객관적으로 인정되는 동의의 범위 안에서 분야 연구를 위해 별도의 동의 없이 처리합니다(대법원 2016. 8. 17. 선고 2014다235080 판결). 이와 별도로, 이 처리는 분야를 기록하는 개인정보처리자의 정당한 이익에 근거하며(개인정보 보호법 제15조 제1항 제6호), 파일은 그 목적 범위 안에서 연구자에게 제공합니다(같은 법 제17조 제1항 제2호).",
              "Information that programmes, organisers, the press, the person, or a gallery or institution that presents the person made public is processed without separate consent for research on the field, within the scope in which consent is objectively recognised from that publication (Supreme Court of Korea, 17 August 2016, 2014Da235080). Independently of that, the processing rests on the controller's legitimate interest in documenting the field (Personal Information Protection Act Art. 15(1)(6)), and files go to researchers within that purpose (Art. 17(1)(2)).",
            )}
          </p>
        </Section>

        <Section title={t("보유 기간과 파기", "Retention and destruction")}>
          <p className="mt-3">
            {t(
              "기록은 기록부를 운영하는 동안 보유합니다. 삭제 요청을 받은 기록은 요청을 처리하는 대로 사이트에서 내리고, 이후 데이터셋 버전에서 뺍니다. 그 기록의 원장 행은 요청을 되돌릴 수 있도록 공개하지 않는 곳에 따로 두며, 파기를 요청하면 백업 사본과 함께 파기합니다. 이때 식별자, 이름, 숨김 상태는 남깁니다. 같은 이름이 새 명단에 나왔을 때 그 기록을 보류하고 공개하지 않기 위해서입니다. 이 항목도 요청하면 파기합니다. 다른 사람도 함께 실린 명단 페이지의 보관본은 그 사람들의 근거로 남습니다. 이미 연구자에게 제공한 사본은 연구자가 서명한 이용 조건에 따라 삭제합니다. Zenodo에 올라간 이전 데이터셋 버전에 그 기록이 있으면 배준형이 Zenodo에 그 버전의 철회를 요청합니다. 다른 사람이 이미 내려받은 공개 데이터셋 사본은 회수할 수 없습니다.",
              "Records are kept while the register runs. A withdrawal request removes the record from the site as soon as the request is handled, and from later dataset versions. The ledger rows behind a withdrawal are kept apart, unpublished, so the request can be reversed, and are destroyed on request together with their backup copies. The identifier, the name and the hidden status are then kept, so that a new roster entry under the same name is held and not published. That entry is destroyed too on request. Kept copies of roster pages that also list other people stay as evidence for those people. Copies already given to researchers are deleted under the terms the researchers signed. Where an earlier dataset version on Zenodo holds the record, the author asks Zenodo to withdraw that version. Copies of the open dataset that others have already downloaded cannot be recalled.",
            )}
          </p>
        </Section>

        <Section title={t("제3자 제공", "Provision to third parties")}>
          <p className="mt-3">
            {t(
              "Zenodo(CERN 운영)에 올린 데이터셋에는 프로그램 표, 기관 표, 집계 표와 명단 파일이 들어 있습니다. 명단 파일은 프로그램이 발표한 내용으로, 누가 어느 프로그램 회차에 참여했는지를 식별자, 이름, 출처 주소와 함께 적은 것입니다. CV에서 뽑은 경력 행(이름 없이 배포판마다 정하는 코드로 묶음)은 데이터셋에 넣지 않고, 배준형이 신원을 확인한 연구자에게 요청에 따라 제공하며, 연구자는 비영리 연구에만 쓰기로 한 이용 조건에 동의합니다. 배준형이 모든 요청을 직접 검토합니다.",
              "The dataset on Zenodo (operated by CERN) holds programme, institution and aggregate tables and the roster files. The roster files repeat what programmes announced: who took part in which programme edition, with the identifier, the names and the source address. Career rows drawn from CVs (without names, under a per-release code) are not in the dataset; the author provides them to identified researchers on request, under terms that limit use to non-commercial research. The author reviews every request.",
            )}
          </p>
        </Section>

        <Section
          title={t(
            "처리 위탁과 국외 처리",
            "Processors and processing outside Korea",
          )}
        >
          <p className="mt-3">
            {t(
              "데이터가 머물거나 지나가는 한국 밖의 모든 곳을 여기에 적습니다. 처리를 맡은 곳은 다음과 같습니다.",
              "Giye records here every place outside Korea where the data rest or pass. The processors are:",
            )}
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
              <thead>
                <tr className="border-b border-border text-left label-caps">
                  <th className="py-2">{t("항목", "Role")}</th>
                  <th>{t("업체(국가)", "Company (country)")}</th>
                  <th>{t("하는 일", "What it does")}</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-border align-top">
                  <td className="py-2">{t("웹 서버", "Web server")}</td>
                  <td className="py-2">
                    Vultr (The Constant Company, {t("미국", "United States")})
                  </td>
                  <td className="py-2">
                    {t(
                      "서버는 서울에 있습니다. 사이트와 요청 메시지를 보관하고, 원장과 보관한 원본의 비공개 백업을 둡니다. 백업은 외부에 제공되지 않습니다.",
                      "The server is located in Seoul, Korea. It stores the site and request messages, and a private backup of the ledger and the kept originals, which is never served.",
                    )}
                  </td>
                </tr>
                <tr className="border-b border-border align-top">
                  <td className="py-2">{t("네트워크", "Network")}</td>
                  <td className="py-2">
                    Cloudflare ({t("미국", "United States")})
                  </td>
                  <td className="py-2">
                    {t(
                      "사이트 트래픽을 자기 네트워크(터널)를 거쳐 서버로 전달합니다.",
                      "Carries site traffic through its network (a tunnel) to the server.",
                    )}
                  </td>
                </tr>
                <tr className="border-b border-border align-top">
                  <td className="py-2">
                    {t("데이터셋 저장소", "Dataset repository")}
                  </td>
                  <td className="py-2">
                    Zenodo (CERN, {t("스위스", "Switzerland")})
                  </td>
                  <td className="py-2">
                    {t(
                      "공개 데이터셋의 각 버전을 보관하고 공개합니다. 이름이 들어 있는 명단 파일이 여기에 포함됩니다.",
                      "Stores and publishes each version of the open dataset, including the roster files with names.",
                    )}
                  </td>
                </tr>
                <tr className="border-b border-border align-top">
                  <td className="py-2">{t("CV 읽기", "Reading CVs")}</td>
                  <td className="py-2">
                    Anthropic ({t("미국", "United States")})
                  </td>
                  <td className="py-2">
                    {t(
                      "언어 모델 Claude로 CV 본문을 읽어 활동 기록 행으로 만듭니다.",
                      "Reads CV text into activity rows through Claude, a language model.",
                    )}
                  </td>
                </tr>
                <tr className="border-b border-border align-top">
                  <td className="py-2">
                    {t("비공개 저장소", "Private repository")}
                  </td>
                  <td className="py-2">
                    {t("배준형의 서버(서울)", "The author's server (Seoul)")};
                    GitHub ({t("미국", "United States")})
                  </td>
                  <td className="py-2">
                    {t(
                      "2026-12-14부터 서울에 있는 배준형의 서버에 둡니다. 그전까지는 비공개 GitHub 저장소에도 있었습니다. 그 저장소는 더 이상 갱신하지 않으며 삭제할 예정입니다.",
                      "Since 2026-12-14 it is kept on the author's server in Seoul. Until then it was also in a private GitHub repository, which is no longer updated and will be deleted.",
                    )}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="mt-3">
            {t(
              "요청 메시지는 서버의 requests.jsonl에만 기록되고, deploy/pull_requests.sh가 그 파일을 배준형의 컴퓨터로 옮길 때까지 서버에 있습니다.",
              "A request message is written only to requests.jsonl on the server, and stays there until deploy/pull_requests.sh moves that file to the author's machine.",
            )}
          </p>
          <p className="mt-3">
            {t(
              "기예의 CV 추출은 대화가 학습에서 제외되도록 설정된 계정의 Claude Code로 했습니다(",
              "Giye's CV extraction was done with Claude Code under an account set to exclude its conversations from training (",
            )}
            {ext(
              "https://www.anthropic.com/legal/privacy",
              t("Anthropic 개인정보 처리방침", "Anthropic privacy policy"),
            )}
            {t(
              "). 기예 패키지는 제공자 인터페이스로 모델을 부르며, 로컬 모델도 그 인터페이스에 있습니다.",
              "). The Giye package calls models through a provider interface, which includes local models.",
            )}
          </p>
        </Section>

        <Section title={t("공개 페이지", "Public pages")}>
          <p className="mt-3">
            {t(
              "사람 페이지는 웹에 공개되어 있어 어느 나라에서나 볼 수 있습니다. 공개된 기록마다 출처가 붙습니다.",
              "Person pages are public on the web and can be viewed from any country. Every published record carries its source.",
            )}
          </p>
        </Section>

        <Section title={t("정보주체의 권리", "Your rights")}>
          <p className="mt-3">
            {t(
              "자기 기록의 출처를 묻고, 기록을 열람하고, 고치고, 처리를 멈추라고 요청할 수 있습니다. 요청은 ",
              "You can ask for the source of your record, see your record, correct it, or ask that its processing stop. Send the request through ",
            )}
            {requestLink}
            {t(
              "에서 한국어나 영어로 보냅니다. 배준형은 10일 안에 처리 결과와 이의를 제기하는 방법을 서면으로 답합니다.",
              ", in Korean or English. The author replies in writing within 10 days with the result and how to object to it.",
            )}
          </p>
          <p className="mt-3">
            {t(
              "비공개된 기록은 이름 없는 표시로 그 주소에 남습니다. 합쳐져 폐기된 식별자는 남은 식별자로 리다이렉트됩니다. 비공개된 사람은 다른 기록과 합쳐지지 않고, 기예 패키지가 만드는 사이트·정규화·분석 결과에서 빠집니다. 원장의 행과 인용된 원본 사본은 요청을 되돌리고 검증할 수 있도록 비공개 저장소에 남습니다. 패키지 밖에서 원장을 직접 읽는 분석과 비공개 이전에 계산된 결과에는 이 처리가 자동으로 적용되지 않습니다.",
              "A hidden record stays at its URL as a tombstone with no name. An identifier retired by a merge redirects to the surviving one. A hidden person is never merged with another record and is left out of what the Giye package builds: the site, the normalised data and its analyses. Their ledger rows and the copies of cited pages stay in private storage so the request can be reversed and checked. An analysis outside the package that reads the ledger directly, and a result computed before the hide, are not covered automatically.",
            )}
          </p>
          <p className="mt-3">
            {t(
              "자기 신고(본인 CV 주소 알림)는 그 주소의 CV를 읽어 확인한 뒤 다음 주간 갱신 때 기록에 반영합니다. 근거는 그 주소의 CV입니다.",
              "A self-report (the address of your own CV) is checked by reading the CV at that address, and the record changes with the next weekly update. The CV at that address is the evidence.",
            )}
          </p>
          <p className="mt-3">
            {t(
              "개인정보 침해에 관해서는 개인정보침해신고센터(",
              "About an infringement of personal information you can also contact the Personal Information Infringement Report Center (",
            )}
            {ext("https://privacy.kisa.or.kr", "privacy.kisa.or.kr")}
            {t(
              ", 국번 없이 118)와 개인정보분쟁조정위원회(",
              ", phone 118) and the Personal Information Dispute Mediation Committee (",
            )}
            {ext("https://www.kopico.go.kr", "kopico.go.kr")}
            {t(", 1833-6972)에 문의할 수 있습니다.", ", 1833-6972).")}
          </p>
        </Section>

        <Section title={t("데이터셋", "Dataset")}>
          <p className="mt-3">
            {t(
              "사이트에는 내려받기, 내보내기, API 기능이 없습니다. 데이터셋은 Zenodo에 공개합니다. 프로그램 표, 기관 표, 집계 표와 명단 파일(식별자, 이름, 참여한 프로그램 회차, 출처 주소)이 들어 있습니다. CV에서 뽑은 경력 행은 요청한 연구자가 이용 조건에 동의하면 제공합니다. 여러 사람을 아우르는 응답에는 아래 '첫 화면이 보내는 것'에 적은 항목만 담깁니다. 기록의 제목과 출처 URL 전체는 한 사람씩 제공합니다.",
              "The site has no download, export or API. The dataset is deposited on Zenodo. It holds programme, institution and aggregate tables and the roster files (identifier, names, programme editions taken part in, source addresses). Career rows drawn from CVs are provided to researchers on request under a data use agreement. A response that covers many people carries only the fields listed under “What one home page load sends” below. A record's title and its full source URL are served one person at a time.",
            )}
          </p>
        </Section>

        <Section
          title={t("첫 화면이 보내는 것", "What one home page load sends")}
        >
          <p className="mt-3">
            {t(
              "첫 화면과 전시 화면(/exhibit)의 그림은 공개된 모든 사람과 모든 기록을 한 번에 받아 그립니다. 한 번의 로드는 다음을 보냅니다. 공개된 사람마다: 식별자, 한글·영문 이름, 참여한 프로그램 회차 코드, CV 확인 여부와 상태, 수집일, 활동 시작 연도, 매체 태그, 지역, 그리고 기록 제목에 여섯 기술 어휘(AI·XR·데이터·바이오·로봇·NFT) 가운데 하나가 처음 나온 해. 공개된 기록마다: 연도, 유형 코드, 수집일, 출처 URL의 도메인(개인 웹사이트라면 그 사람의 사이트 주소), 그리고 두 사람 이상의 기록에 나오는 장소일 때만 그 장소명. 그 밖에 프로그램 목록과 인원, 데이터셋 버전 목록, 첫 화면의 배치 순서가 갑니다. 기록의 제목과 출처 URL 전체는 보내지 않습니다.",
              "The home image and the exhibit (/exhibit) are drawn from every published person and every published record, received at once. One load sends: for each published person, the identifier, Korean and English names, the programme edition codes they took part in, whether a CV was found, status, collection date, the year active since, medium tags, regions, and the first year a record title names each of six technology words (AI, XR, data, bio, robot, NFT); for each published record, its year, type code, collection date, the domain of its source URL (for a personal website, that person's site address), and the venue only when that venue occurs on records of two or more people. It also sends the programme list with counts, the list of dataset versions and the order of the home ring. It does not send record titles or full source URLs.",
            )}
          </p>
        </Section>

        <Section title={t("요청 한도", "Request limits")}>
          <p className="mt-3">
            {t(
              "대량 복제를 막기 위해 서버는 방문자 IP마다 요청을 셉니다. 1분에 120회를 넘거나, 10분 안에 서로 다른 주소 80개를 넘게 열면 그 IP는 15분 동안 사이트 전체에서 429 응답을 받습니다. 서로 다른 주소에는 작가 페이지, 첫 화면에서 연 기록 한 장, 검색어 하나, 없는 페이지가 각각 하나로 셉니다. 같은 IP를 쓰는 사람들(학교·학회 무선망)은 한도를 함께 씁니다. 검색 엔진 크롤러는 1분에 60회입니다. 사용자 에이전트가 없거나 HTTP 라이브러리·헤드리스 브라우저인 요청은 403을 받으므로, 자동 접근성 검사는 일반 브라우저의 사용자 에이전트로 해야 합니다. 이 IP 계수는 서버 메모리에만 있고 기록으로 남기지 않습니다.",
              "To stop bulk copying, the server counts requests per visitor IP. More than 120 requests in one minute, or more than 80 distinct addresses within 10 minutes, blocks that IP from the whole site for 15 minutes (HTTP 429). Each artist page, each record opened on the home ring, each search query and each missing page counts as one distinct address. People behind one IP (a university or conference network) share these limits. Search crawlers may make 60 requests a minute. A request with no user agent, or from an HTTP library or a headless browser, gets 403, so automated accessibility checks need a normal browser user agent. The counters live only in the server's memory and are not logged.",
            )}
          </p>
        </Section>

        <Section title={t("시행일", "Effective date")}>
          <p className="mt-3">
            {t(
              "이 방침은 2026-12-14부터 시행합니다.",
              "This policy takes effect on 2026-12-14.",
            )}
          </p>
          <p className="mt-3 text-sm text-muted-foreground">
            {t(
              "2026-12-14: 전면 개정. 사람 페이지에서 CV의 거주 문구에서 끌어낸 국가와 지역 값을 뺐습니다.",
              "2026-12-14: full rewrite; the country and region derived from a CV's base phrase removed from person pages.",
            )}
          </p>
          <p className="mt-3 text-sm text-muted-foreground">
            {t(
              "2026-12-14: 명단 파일(식별자, 이름, 참여한 프로그램 회차, 출처 주소)을 Zenodo의 공개 데이터셋에 넣기로 했습니다. CV에서 뽑은 경력 행은 요청제로 둡니다.",
              "2026-12-14: the roster files (identifier, names, programme editions, source addresses) become part of the open dataset on Zenodo. Career rows drawn from CVs stay on request.",
            )}
          </p>
        </Section>
      </div>
    </div>
  );
}
