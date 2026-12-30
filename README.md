# 🔮 패치노트 예언자 (Patchnote Oracle)

> 운영진의 한 줄, 그 속에 숨은 진실을 읽어라.

**모호한 패치노트 문장 하나**를 읽고, 실제로 벌어질 일(버프 · 너프 · 잠수함 패치 · 치명적 버그 · 긴급점검 · 보상 사료)을 맞히는 유쾌한 추리·예언 퀴즈 게임입니다.
단일 정적 `index.html`(HTML + CSS + Vanilla JS, 외부 요청 0)로 동작하며, GitHub Pages에서 바로 플레이할 수 있습니다.

- **플레이**: https://zciop.github.io/patchnote-oracle/
- **저장소**: https://github.com/zciop/patchnote-oracle

> ⚠️ **면책**: 등장하는 게임명 · 운영사 · 커뮤니티 · 댓글 · 수치는 전부 **가상의 픽션**입니다. 실존 게임 및 운영사와 무관합니다.

---

## 게임 루프

1. 운영자가 올린 **모호한 패치노트 한 줄**을 읽습니다.
   - “일부 비정상적인 상호작용을 개선했습니다.”
   - “플레이어 피드백을 반영해 난이도를 조정했습니다.”
   - “서버 안정성을 대폭 강화했습니다.” …
2. **예언 선택지 3개**(카테고리 칩 + 한 줄 예언 + 설명) 중 하나를 고릅니다.
   - 카테고리: `버프` · `너프` · `잠수함 패치` · `치명적 버그` · `긴급점검` · `보상 사료`
3. 선택 즉시 **“예언 적중!” / “빗나감!” 스탬프**와 함께
   - 실제 패치 결과 · **커뮤니티 베스트 댓글 2개** · 내 예언 비교
   - **신뢰도(예언 적중률)** 변화(▲/▼)와 **연속 콤보** 변동
   을 보여줍니다.
4. 한 판은 **8~10라운드**(매번 무작위), 14개 가상 패치노트 풀에서 옵션 순서까지 섞어 출제합니다.
5. 마지막 라운드 뒤 **예언 성적표**에서 예언가 등급(5단계) · 회차별 기록 · 최고 기록을 확인하고 **성적표 텍스트를 복사**할 수 있습니다.

### 예언가 등급 (적중률 기준)

| 등급 | 적중률 | 별 |
|---|---|---|
| 오라클 1티어 | 85% 이상 | ★★★★★ |
| 커뮤 장로 | 70% ~ 84% | ★★★★ |
| 패치 독심술사 | 55% ~ 69% | ★★★ |
| 행복회로 가동중 | 35% ~ 54% | ★★ |
| 운영진의 먹잇감 | 35% 미만 | ★ |

### 기록 저장 (`localStorage`)

- 키: **`patchnote-oracle.v1`**
- 저장값: `bestRate`(역대 최고 적중률) · `bestCombo`(역대 최고 연속 콤보) · `runs`(누적 판 수) · `lastPlayedAt`
- 새로고침 후에도 최고 기록이 유지되며, 성적표 복사는 Clipboard API → `execCommand('copy')` 폴백 순으로 동작합니다.

---

## 디자인 · 접근성

- 따뜻한 크림/아케이드 매거진 톤: 오프화이트 페이퍼(`#F5ECD8`/`#FFFBF0`) · 딥 차콜 잉크(`#241F18`) · 앰버/포레스트/러스트 포인트. 다크 대시보드 톤 없음.
- 세리프 볼드 헤드라인 + 큰 터치 버튼(선택지·주요 버튼 최소 높이 48px 이상), 카드 좌·상단 컬러 강조선 없음.
- 데스크톱(1440×900)과 모바일(390×844) 모두 가로 넘침 0.
- `prefers-reduced-motion` 존중, 키보드 포커스 링, `aria-label`/`aria-live`/`role="progressbar"` 적용.
- 외부 폰트 · CDN · 이미지 요청 **0** — 아이콘과 파비콘은 인라인 SVG / data URI.

## 검증 (Playwright E2E)

배포 전·후 아래를 Playwright(Chromium)로 자동 검증합니다. CI는 로컬 모드(`PO_SKIP_LIVE=1`)로 돌고, 라이브 스모크는 배포 후 `PO_LIVE_URL`로 직접 실행합니다.

- **데스크톱 1440×900**: 정답·오답 혼합 경로로 한 판 완주 → 등급(커뮤 장로) · 별점 4개 · 회차별 점수판 → 성적표 복사(클립보드 텍스트 확인) → 새로고침 후 최고 기록 유지
- **모바일 390×844**: 전부 정답(오라클 1티어 · 100%) · 전부 오답(운영진의 먹잇감 · 0%) 두 판 완주 → 역대 최고 기록 유지 → 새로고침 후 유지
- **공통**: 콘솔 에러 0 · 페이지 에러 0 · 외부 요청 0 · 1440/390 모두 가로 넘침 0 · 선택지·주요 버튼 터치 높이 48px 이상 · `localStorage['patchnote-oracle.v1']` 값 확인
- **라이브 스모크**: 배포된 Pages URL에서 시작 → 1라운드 정답 판정 → 콘솔 에러 0 · 동일 출처 외 요청 0 · 모바일 가로 넘침 0
- 로컬 모드 E2E(`PO_SKIP_LIVE=1`, CI 기본) 기준 **172/172 체크 통과** (한 판의 라운드 수가 8~10으로 매번 달라 체크 수는 실행마다 조금씩 변동)
- 스크린샷(`test-artifacts/screenshots/`): `desktop-start.png`, `desktop-round.png`, `desktop-verdict.png`, `desktop-verdict-miss.png`, `desktop-ending.png`, `mobile-round.png`, `mobile-verdict.png`, `mobile-verdict-miss.png`, `mobile-ending.png`, `mobile-ending-low.png` 등 (라이브 스모크까지 돌리면 `live-desktop.png` 추가)
- 게임에는 읽기 전용 테스트 훅 `window.__PO_TEST__`(`state()`, `correctIndex()`, `screen()`, `record()`)가 있어 정답/오답 경로를 의도적으로 구성할 수 있습니다.

## GitHub Pages 배포

- `.github/workflows/pages.yml` — `main` 푸시 시 `actions/configure-pages@v5` → `actions/upload-pages-artifact@v3` → `actions/deploy-pages@v4`로 배포 (Settings → Pages → Source: **GitHub Actions**).
- `.github/workflows/ci.yml` — 푸시/PR마다 **정적 검사 + E2E**: 정적 검사(필수 문구, 외부 `src`/`href` 0, SHA-256 출력) 뒤 Playwright E2E(로컬 모드 `PO_SKIP_LIVE=1`, Python 3.12 + Chromium)를 실행합니다.
- 루트 `index.html` 하나로 동작하므로 별도 빌드 단계가 없습니다.

## 파일

| 파일 | 설명 |
|---|---|
| `index.html` | 게임 전체 (단일 파일, 외부 의존성 0) |
| `.github/workflows/pages.yml` | GitHub Pages 배포 워크플로 |
| `.github/workflows/ci.yml` | 푸시/PR마다 정적 검사(필수 문구, 외부 `src`/`href` 0, SHA-256 출력) + Playwright E2E(`PO_SKIP_LIVE=1`, Python 3.12 + Chromium) |
| `README.md` | 이 문서 |
| `LICENSE` | MIT License © 2026 zciop |

## English

**Patchnote Oracle** is a single-file, offline-capable browser quiz/satire game: read one intentionally vague patch note from a fictional game operator and predict what *actually* happened — a buff, a nerf, a stealth nerf, a critical bug, emergency maintenance, or a compensation crumb. Each run lasts 8–10 rounds drawn from 14 fictional scenarios; every pick is judged instantly with a rubber-stamp verdict, the real outcome, two fictional community top comments, a confidence (accuracy) gauge and a streak combo. The final report assigns one of five oracle tiers, saves best accuracy / best combo / total runs to `localStorage` under `patchnote-oracle.v1`, and offers a one-tap copy of the scorecard. Warm cream arcade-magazine aesthetic, serif headlines, large touch targets, zero external requests. All games, operators, communities and comments are 100% fictional.

## License

MIT © 2026 zciop — see [LICENSE](LICENSE).
