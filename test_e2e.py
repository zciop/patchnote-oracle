#!/usr/bin/env python3
"""패치노트 예언자 (Patchnote Oracle) E2E 검증 — Playwright

실행:
    python3 test_e2e.py                          # 로컬 file:// 검증 (+ 라이브 스모크)
    python3 test_e2e.py --live                   # 라이브 스모크만
    PO_SKIP_LIVE=1 python3 test_e2e.py           # 로컬만 (CI 기본)

산출물:
    test-results.json                  (기계 판독용 결과)
    test-results.md                    (사람이 읽는 요약)
    test-artifacts/screenshots/*.png   (데스크톱 1440×900 · 모바일 390×844 · 라이브)
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
HTML_PATH = HERE / "index.html"
HTML_URI = HTML_PATH.resolve().as_uri()
SHOTS_DIR = pathlib.Path(os.environ.get("PO_SHOTS_DIR", str(HERE / "test-artifacts" / "screenshots")))
LIVE_URL = os.environ.get("PO_LIVE_URL", "https://zciop.github.io/patchnote-oracle/")

from playwright.sync_api import sync_playwright  # noqa: E402

CLIPBOARD_MOCK = """
(() => {
  const mock = { writeText: (t) => { window.__copiedText = String(t); return Promise.resolve(); } };
  try { Object.defineProperty(navigator, 'clipboard', { value: mock, configurable: true }); } catch (e) {}
})();
"""

OVERFLOW_JS = """
() => {
  const vw = document.documentElement.clientWidth;
  const doc = document.documentElement;
  const bad = [];
  const all = document.querySelectorAll('body *');
  for (const el of all) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    if (r.right > vw + 0.75 || r.left < -0.75) {
      bad.push((el.tagName + '.' + (el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className)).trim() + ' L=' + Math.round(r.left) + ' R=' + Math.round(r.right));
    }
  }
  return { vw, sw: doc.scrollWidth, bw: document.body.scrollWidth, bad: bad.slice(0, 6) };
}
"""

results: list[dict] = []
console_errors: list[str] = []
page_errors: list[str] = []
external_requests: list[str] = []
screenshots: dict[str, str] = {}


def check(name: str, ok: bool, detail: str = "") -> bool:
    ok = bool(ok)
    results.append({"name": name, "pass": ok, "detail": str(detail)})
    print(("  PASS  " if ok else "  FAIL  ") + name + (f" — {detail}" if detail else ""))
    return ok


def attach(page, label: str, allowed_prefix: str):
    page.on("pageerror", lambda exc: page_errors.append(f"[{label}] {exc}"))
    page.on("console", lambda msg: console_errors.append(f"[{label}] {msg.text}") if msg.type == "error" else None)

    def _on_request(req):
        url = req.url
        if url.startswith(allowed_prefix) or url.startswith("data:") or url.startswith("blob:"):
            return
        external_requests.append(f"[{label}] {url}")

    page.on("request", _on_request)


def shot(page, name: str, full: bool = False) -> str:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    p = SHOTS_DIR / f"{name}.png"
    page.screenshot(path=str(p), full_page=full)
    screenshots[name] = str(p)
    return str(p)


def overflow(page) -> dict:
    return page.evaluate(OVERFLOW_JS)


def norm(s: str) -> str:
    return " ".join(s.split())


def check_overflow(page, label: str) -> None:
    page.wait_for_timeout(420)  # 스탬프 등 입장 애니메이션 종료 후 측정
    o = overflow(page)
    ok = o["sw"] <= o["vw"] and o["bw"] <= o["vw"] and not o["bad"]
    check(f"가로 넘침 0 ({label})", ok, f"vw={o['vw']} scrollWidth={o['sw']} body={o['bw']}" + (f" bad={o['bad']}" if o["bad"] else ""))


def wait_screen(page, name: str, label: str = ""):
    try:
        page.wait_for_function(f"() => window.__PO_TEST__ && window.__PO_TEST__.screen() === '{name}'", timeout=6000)
    except Exception:
        cur = page.evaluate("() => window.__PO_TEST__ ? window.__PO_TEST__.screen() : 'nohook'")
        dbg = SHOTS_DIR / f"debug-timeout-{name}.png"
        try:
            page.screenshot(path=str(dbg))
        except Exception:
            pass
        raise RuntimeError(f"wait_screen({name}) timed out; current={cur}; recent={[r['name'] for r in results[-5:]]}")
    page.wait_for_timeout(300)  # 화면 입장 애니메이션(.2s) 종료 후 상호작용


def click_next(page):
    page.locator("#nextBtn").click()
    page.wait_for_timeout(120)


def click_choice(page, idx: int):
    btn = page.locator(f'.choice[data-i="{idx}"]')
    btn.click()
    page.wait_for_timeout(60)


def play_run(page, chooser):
    """chooser(k, correct_index) -> index. 한 판을 끝까지 완주하고 궤적을 돌려준다."""
    st = page.evaluate("() => window.__PO_TEST__.state()")
    total = st["total"]
    trace = []
    for k in range(total):
        wait_screen(page, "round")
        st = page.evaluate("() => window.__PO_TEST__.state()")
        assert st["i"] == k and st["answered"] is False, st
        ci = page.evaluate("() => window.__PO_TEST__.correctIndex()")
        pick = chooser(k, ci)
        page.locator(f'.choice[data-i="{pick}"]').click()
        wait_screen(page, "verdict")
        st2 = page.evaluate("() => window.__PO_TEST__.state()")
        hit = st2["history"][-1]["hit"]
        trace.append({"k": k, "pick": pick, "ci": ci, "hit": hit, "streak": st2["streak"], "hits": st2["hits"]})
        yield_state = {
            "k": k, "total": total, "hit": hit, "streak": st2["streak"],
            "hits": st2["hits"], "answered": st2["answered"] is None or st2["i"] + 1,
        }
        if k < total - 1:
            click_next(page)
            wait_screen(page, "round")
        else:
            click_next(page)
            wait_screen(page, "end")
    return trace


def run_local(browser):
    # ───────────────────────── 데스크톱 1440×900 (정답·오답 혼합 경로) ─────────────────────────
    print("\n== DESKTOP 1440×900 ==")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    ctx.add_init_script(CLIPBOARD_MOCK)
    page = ctx.new_page()
    attach(page, "desktop", HTML_URI.split("index.html")[0])
    page.goto(HTML_URI)
    page.wait_for_function("() => window.__PO_TEST__ !== undefined")
    page.wait_for_timeout(250)

    check("데스크톱 시작화면 표시", page.evaluate("() => window.__PO_TEST__.screen()") == "start")
    title = page.title()
    check("title 확인", "패치노트 예언자" in title, title)
    check("시작화면 커버 헤드라인", page.locator(".cover-title").is_visible() and "일부" in page.locator(".cover-title").inner_text())
    check("시작화면 면책 문구", "가상의 픽션" in page.locator(".disclaimer").first.inner_text())
    check("첫 방문 최고 기록 빈 상태", page.locator("#recRate").inner_text().strip() == "—", page.locator("#recRate").inner_text())
    check_overflow(page, "desktop start")
    shot(page, "desktop-start")
    check("시작 버튼 터치 크기 ≥ 48px", page.locator("#startBtn").bounding_box()["height"] >= 48, str(round(page.locator("#startBtn").bounding_box()["height"])))

    page.locator("#startBtn").click()
    wait_screen(page, "round")
    st = page.evaluate("() => window.__PO_TEST__.state()")
    total = st["total"]
    check("라운드 수 8~10", 8 <= total <= 10, f"total={total}")
    check("라운드 1: 선택지 3개", page.locator(".choice").count() == 3)
    check("HUD 라운드 표기", page.locator("#hudRound").inner_text() == "1" and page.locator("#hudTotal").inner_text() == str(total))
    check("HUD 신뢰도 초기 '—'", page.locator("#hudRate").inner_text() == "—")
    check("진행 점(pips) 개수 = 라운드 수", page.locator("#pips .pip").count() == total)
    check("패치노트 카드 텍스트 존재", len(page.locator("#rNote").inner_text()) > 5, page.locator("#rNote").inner_text())
    check("선택지 터치 크기 ≥ 48px", min(page.locator(".choice").nth(i).bounding_box()["height"] for i in range(3)) >= 48)
    check_overflow(page, "desktop round")
    shot(page, "desktop-round")

    # 혼합 경로: 0~4 정답, 5~6 오답, 7~끝 정답 → 모든 total에서 70%대(커뮤 장로)
    desktop_hit_shots = {"hit": 0, "miss": 0}
    trace = []
    for k in range(total):
        wait_screen(page, "round")
        ci = page.evaluate("() => window.__PO_TEST__.correctIndex()")
        pick = ci if (k < 5 or k >= 7) else (ci + 1) % 3
        page.locator(f'.choice[data-i="{pick}"]').click()
        wait_screen(page, "verdict")
        st = page.evaluate("() => window.__PO_TEST__.state()")
        last = st["history"][-1]
        stamp = page.locator("#stamp").inner_text()
        is_hit = last["hit"]
        check(f"라운드 {k+1} 판정 스탬프", stamp == ("예언 적중!" if is_hit else "빗나감!"), f"stamp={stamp} hit={is_hit}")
        check(f"라운드 {k+1} 판정 카드 클래스", page.locator("#verdictCard").evaluate("el => el.classList.contains('is-hit') ? 'hit' : (el.classList.contains('is-miss') ? 'miss' : 'none')") == ("hit" if is_hit else "miss"))
        check(f"라운드 {k+1} 베스트 댓글 2개", page.locator("#comments .comment").count() == 2)
        check(f"라운드 {k+1} 실제 결과 유형 칩", page.locator("#vType").inner_text().strip() == last["actual"], page.locator("#vType").inner_text())
        d_rate = norm(page.locator("#dRate").inner_text())
        d_combo = norm(page.locator("#dCombo").inner_text())
        check(f"라운드 {k+1} 신뢰도 변동 표기", ("%" in d_rate) and ("→" in d_rate), d_rate)
        check(f"라운드 {k+1} 콤보 표기", (f"{st['streak']} 연속" in d_combo) if is_hit else ("0" in d_combo and "끊김" in d_combo), d_combo)
        expected_hits = sum(1 for t in trace if t["hit"]) + (1 if is_hit else 0)
        check(f"라운드 {k+1} 누적 적중 수", st["hits"] == expected_hits, f"hits={st['hits']} expected={expected_hits}")
        trace.append({"hit": is_hit})
        nb = page.locator("#nextBtn").inner_text()
        want_nb = "예언 성적표 보기 →" if k == total - 1 else "다음 패치노트 →"
        check(f"라운드 {k+1} 다음 버튼 문구", nb.strip() == want_nb, nb)
        check_overflow(page, f"desktop verdict r{k+1}")
        if is_hit and desktop_hit_shots["hit"] == 0:
            shot(page, "desktop-verdict")
            desktop_hit_shots["hit"] += 1
        if (not is_hit) and desktop_hit_shots["miss"] == 0:
            shot(page, "desktop-verdict-miss")
            desktop_hit_shots["miss"] += 1
        page.locator("#nextBtn").click()
        if k == total - 1:
            wait_screen(page, "end")
        else:
            wait_screen(page, "round")

    st = page.evaluate("() => window.__PO_TEST__.state()")
    res = st["result"]
    hits = st["hits"]
    rate = round(hits / total * 100)
    check("데스크톱 완주: done=true", st["done"] is True)
    check("데스크톱 적중/오답 혼합 경로", 0 < hits < total, f"hits={hits}/{total}")
    check("데스크톱 적중률 일치", res["rate"] == rate, f"{res['rate']} vs {rate}")
    check("데스크톱 등급 = 커뮤 장로", res["tier"] == "커뮤 장로" and res["stars"] == 4, f"{res['tier']} ({res['stars']}★)")
    check("엔딩 등급 제목", page.locator("#gradeTier").inner_text() == "커뮤 장로")
    check("엔딩 적중률 숫자", page.locator("#gradeRate").inner_text() == str(rate), page.locator("#gradeRate").inner_text())
    check("엔딩 별 4개 점등", page.locator("#gradeStars .star.on").count() == 4)
    check("엔딩 점수판 정답/오답 행", page.locator("#scoreList .score-row").count() == total and page.locator("#scoreList .is-hit").count() == hits and page.locator("#scoreList .is-miss").count() == total - hits)
    check("엔딩 통계 적중", page.locator("#endHits").inner_text() == f"{hits} / {total}", page.locator("#endHits").inner_text())
    check("엔딩 NEW BEST 표시(첫 판)", page.locator("#newBest").is_visible() and "첫 성적표" in page.locator("#newBest").inner_text())
    check("엔딩 역대 최고 적중률", page.locator("#endBestRate").inner_text() == f"{rate}%")
    check("엔딩 누적 판 수", page.locator("#endRuns").inner_text() == "1판")
    check_overflow(page, "desktop end")
    shot(page, "desktop-ending")
    shot(page, "desktop-ending-full", full=True)

    # 결과 복사
    page.locator("#copyBtn").click()
    page.wait_for_timeout(250)
    copied = page.evaluate("() => window.__copiedText || ''")
    btn_text = page.locator("#copyBtn").inner_text()
    check("복사 버튼 피드백", "복사됨" in btn_text, btn_text)
    check("클립보드 텍스트: 제목", "패치노트 예언자" in copied)
    check("클립보드 텍스트: 등급·적중률", ("커뮤 장로" in copied) and (f"{hits}번 적중 ({rate}%)" in copied), copied.splitlines()[1] if len(copied.splitlines()) > 1 else copied)
    rows = len(re.findall(r"^\d+\. (?:✓|✗) ", copied, flags=re.M))
    check("클립보드 텍스트: 회차별 기록", rows == total and copied.count("✓") + copied.count("✗") == total, f"rows={rows} total={total}")
    check("클립보드 텍스트: 배포 URL", "https://zciop.github.io/patchnote-oracle/" in copied)
    check("복사 안내 문구", "클립보드" in page.locator("#copyNote").inner_text())
    (HERE / "test-artifacts").mkdir(exist_ok=True)
    (HERE / "test-artifacts" / "copied-scorecard.txt").write_text(copied, encoding="utf-8")

    # localStorage + reload 유지
    raw = page.evaluate("() => localStorage.getItem('patchnote-oracle.v1')")
    rec = json.loads(raw) if raw else {}
    check("localStorage 키 'patchnote-oracle.v1'", raw is not None)
    check("저장값: 최고 적중률/콤보/판 수", rec.get("bestRate") == rate and rec.get("bestCombo") == st["bestStreak"] and rec.get("runs") == 1, str(rec))
    page.reload()
    page.wait_for_function("() => window.__PO_TEST__ !== undefined")
    page.wait_for_timeout(250)
    check("reload 후 시작화면", page.evaluate("() => window.__PO_TEST__.screen()") == "start")
    check("reload 후 최고 적중률 유지", page.locator("#recRate").inner_text() == f"{rate}%", page.locator("#recRate").inner_text())
    check("reload 후 최고 콤보 유지", page.locator("#recCombo").inner_text() == str(st["bestStreak"]), page.locator("#recCombo").inner_text())
    check("reload 후 누적 판 수 유지", page.locator("#recRuns").inner_text() == "1판", page.locator("#recRuns").inner_text())
    check("reload 후 훅 record() 일치", page.evaluate("() => window.__PO_TEST__.record()")["bestRate"] == rate)
    check_overflow(page, "desktop start after reload")
    shot(page, "desktop-start-record")
    ctx.close()

    # ───────────────────────── 모바일 390×844 ─────────────────────────
    print("\n== MOBILE 390×844 ==")
    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    mctx.add_init_script(CLIPBOARD_MOCK)
    mp = mctx.new_page()
    attach(mp, "mobile", HTML_URI.split("index.html")[0])
    mp.goto(HTML_URI)
    mp.wait_for_function("() => window.__PO_TEST__ !== undefined")
    mp.wait_for_timeout(250)
    check("모바일 시작화면 표시", mp.evaluate("() => window.__PO_TEST__.screen()") == "start")
    check("모바일 시작화면 최고 기록(빈 상태)", mp.locator("#recRateM").inner_text().strip() == "—")
    check_overflow(mp, "mobile start")
    shot(mp, "mobile-start")
    sb = mp.locator("#startBtn").bounding_box()
    check("모바일 시작 버튼 폭·높이", sb["width"] >= 280 and sb["height"] >= 48, f"{round(sb['width'])}×{round(sb['height'])}")

    mp.locator("#startBtn").click()
    wait_screen(mp, "round")
    mst = mp.evaluate("() => window.__PO_TEST__.state()")
    mtotal = mst["total"]
    check("모바일 라운드 1 진입", mp.evaluate("() => window.__PO_TEST__.screen()") == "round" and mtotal >= 8, f"total={mtotal}")
    check("모바일 선택지 3개", mp.locator(".choice").count() == 3)
    check("모바일 선택지 터치 크기 ≥ 48px", min(mp.locator(".choice").nth(i).bounding_box()["height"] for i in range(3)) >= 48, str([round(mp.locator(".choice").nth(i).bounding_box()["height"]) for i in range(3)]))
    check_overflow(mp, "mobile round")
    shot(mp, "mobile-round")

    # Run A: 전부 정답 → 오라클 1티어 (100%)
    for k in range(mtotal):
        wait_screen(mp, "round")
        ci = mp.evaluate("() => window.__PO_TEST__.correctIndex()")
        mp.locator(f'.choice[data-i="{ci}"]').click()
        wait_screen(mp, "verdict")
        stv = mp.evaluate("() => window.__PO_TEST__.state()")
        check(f"모바일 정답 경로 r{k+1} 적중", stv["history"][-1]["hit"] is True and mp.locator("#stamp").inner_text() == "예언 적중!")
        if k == 0:
            check_overflow(mp, "mobile verdict")
            shot(mp, "mobile-verdict")
            check("모바일 판정 신뢰도 100%", mp.locator("#hudRate").inner_text() == "100%")
        mp.locator("#nextBtn").click()
        if k == mtotal - 1:
            wait_screen(mp, "end")
        else:
            wait_screen(mp, "round")
    stv = mp.evaluate("() => window.__PO_TEST__.state()")
    check("모바일 만점: 오라클 1티어", stv["result"]["tier"] == "오라클 1티어" and stv["result"]["rate"] == 100 and stv["result"]["stars"] == 5, str(stv["result"]))
    check("엔딩 별 5개 점등", mp.locator("#gradeStars .star.on").count() == 5)
    check("모바일 100% NEW BEST", mp.locator("#newBest").is_visible() and "NEW BEST" in mp.locator("#newBest").inner_text())
    check_overflow(mp, "mobile end perfect")
    shot(mp, "mobile-ending")
    shot(mp, "mobile-ending-full", full=True)
    mp.locator("#copyBtn").click()
    mp.wait_for_timeout(250)
    mcopied = mp.evaluate("() => window.__copiedText || ''")
    check("모바일 복사 피드백", "복사됨" in mp.locator("#copyBtn").inner_text())
    check("모바일 클립보드 텍스트", ("오라클 1티어" in mcopied) and ("100%" in mcopied) and ("1. ✓" in mcopied), mcopied.splitlines()[1] if len(mcopied.splitlines()) > 1 else mcopied)
    rec1 = mp.evaluate("() => window.__PO_TEST__.record()")
    check("모바일 Run A 저장값", rec1["bestRate"] == 100 and rec1["bestCombo"] == mtotal and rec1["runs"] == 1, str(rec1))

    # Run B: 전부 오답 → 운영진의 먹잇감 (0%), 최고 기록은 유지
    mp.locator("#againBtn").click()
    wait_screen(mp, "round")
    check("한 판 더: 새 판 라운드 1", mp.evaluate("() => window.__PO_TEST__.state().i") == 0 and mp.locator("#hudRate").inner_text() == "—")
    btotal = mp.evaluate("() => window.__PO_TEST__.state().total")
    check("한 판 더: 새 판 라운드 수 8~10", 8 <= btotal <= 10, f"total={btotal}")
    for k in range(btotal):
        wait_screen(mp, "round")
        ci = mp.evaluate("() => window.__PO_TEST__.correctIndex()")
        wrong = (ci + 1) % 3
        mp.locator(f'.choice[data-i="{wrong}"]').click()
        wait_screen(mp, "verdict")
        stv = mp.evaluate("() => window.__PO_TEST__.state()")
        if k == 0:
            check("오답 경로 r1 빗나감 스탬프", mp.locator("#stamp").inner_text() == "빗나감!" and mp.locator("#verdictCard").evaluate("el => el.classList.contains('is-miss')"))
            check("오답 경로 r1 HUD 신뢰도 0%", mp.locator("#hudRate").inner_text() == "0%")
            check("오답 경로 r1 콤보 0", mp.locator("#hudCombo").inner_text() == "0")
            check_overflow(mp, "mobile verdict miss")
            shot(mp, "mobile-verdict-miss")
        check(f"모바일 오답 경로 r{k+1} 빗나감", stv["history"][-1]["hit"] is False and stv["hits"] == 0)
        mp.locator("#nextBtn").click()
        if k == btotal - 1:
            wait_screen(mp, "end")
        else:
            wait_screen(mp, "round")
    stv = mp.evaluate("() => window.__PO_TEST__.state()")
    check("모바일 0점: 운영진의 먹잇감", stv["result"]["tier"] == "운영진의 먹잇감" and stv["result"]["rate"] == 0 and stv["result"]["stars"] == 1, str(stv["result"]))
    check("먹잇감 등급 제목", mp.locator("#gradeTier").inner_text() == "운영진의 먹잇감")
    check("0점은 NEW BEST 아님", not mp.locator("#newBest").is_visible())
    check("역대 최고 적중률 100% 유지", mp.locator("#endBestRate").inner_text() == "100%" and mp.locator("#endCombo").inner_text() == f"{mtotal}연속", mp.locator("#endBestRate").inner_text() + " / " + mp.locator("#endCombo").inner_text())
    check("누적 판 수 2판", mp.locator("#endRuns").inner_text() == "2판")
    check_overflow(mp, "mobile end low")
    shot(mp, "mobile-ending-low")
    mp.reload()
    mp.wait_for_function("() => window.__PO_TEST__ !== undefined")
    mp.wait_for_timeout(250)
    check("모바일 reload 후 최고 적중률 유지", mp.locator("#recRateM").inner_text() == "100%", mp.locator("#recRateM").inner_text())
    check("모바일 reload 후 최고 콤보 유지", mp.locator("#recComboM").inner_text() == str(mtotal), mp.locator("#recComboM").inner_text())
    check("모바일 reload 후 누적 판 수 유지", mp.locator("#recRunsM").inner_text() == "2판", mp.locator("#recRunsM").inner_text())
    check_overflow(mp, "mobile start after reload")
    shot(mp, "mobile-start-record")
    mctx.close()

    # ───────────────────────── 정적 검사 ─────────────────────────
    print("\n== STATIC ==")
    html = HTML_PATH.read_text(encoding="utf-8")
    # growth hook v1(#gh-hub)은 다른 탭으로 나가는 <a href> 링크만 추가한다 — 리소스를 불러오지 않는다.
    src_refs = re.findall(r'src\s*=\s*["\']\s*https?://', html)
    check("외부 src 0 (외부 리소스 로드 없음)", len(src_refs) == 0, str(src_refs))
    urls = re.findall(r"https?://[^\s'\"<>)]+", html)
    deploy_urls = {"https://zciop.github.io/patchnote-oracle/", "https://zciop.github.io/patchnote-oracle/og.png"}  # 배포 주소(페이지) + OG 이미지
    link_urls = {"https://zciop.github.io/%s/" % g for g in (
        "csat-d100", "pixel-detective", "last-review", "shrink-price", "dinner-nunchi", "room-war", "leave-at-six",
    )} | {
        "https://github.com/zciop/patchnote-oracle/issues",
        "https://zciop.github.io/jopan-i/",
        "https://github.com/zciop/steam-page-lint",
        "https://github.com/zciop/hangul-ui-lint",
    }  # growth hook: 이웃 게임 7개 + GitHub Issues + 코어 교차 링크 3개
    check("HTML 내 URL은 배포 주소·이웃 게임 7개·GitHub Issues·SVG 네임스페이스뿐", set(u for u in urls if not u.startswith("http://www.w3.org/")) == deploy_urls | link_urls, str(sorted(set(urls))))
    check("외부 요청 0 (실제 네트워크)", len(external_requests) == 0, str(external_requests[:3]))
    check("콘솔 에러 0", len(console_errors) == 0, str(console_errors[:3]))
    check("페이지 에러 0", len(page_errors) == 0, str(page_errors[:3]))
    check("index.html 내부 경로/개인정보 없음", ("/workspace" not in html) and ("zciop-nk" not in html) and ("@gmail" not in html))
    check("면책 문구 포함", "가상의 픽션" in html and "실존 게임" in html)
    check("localStorage 키 문자열", "patchnote-oracle.v1" in html)


def run_live(browser):
    print("\n== LIVE SMOKE ==")
    live_dir = SHOTS_DIR
    allowed = LIVE_URL.split("/patchnote-oracle")[0] + "/patchnote-oracle/"
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    ctx.add_init_script(CLIPBOARD_MOCK)
    page = ctx.new_page()
    attach(page, "live", allowed)
    page.goto(LIVE_URL, wait_until="load")
    page.wait_for_function("() => window.__PO_TEST__ !== undefined", timeout=30000)
    page.wait_for_timeout(300)
    check("라이브: HTTP 200 응답 본문", "패치노트 예언자" in page.content())
    check("라이브: title", "패치노트 예언자" in page.title(), page.title())
    check("라이브: 시작화면", page.evaluate("() => window.__PO_TEST__.screen()") == "start")
    check_overflow(page, "live desktop start")
    shot(page, "live-desktop")
    page.locator("#startBtn").click()
    wait_screen(page, "round")
    ci = page.evaluate("() => window.__PO_TEST__.correctIndex()")
    page.locator(f'.choice[data-i="{ci}"]').click()
    wait_screen(page, "verdict")
    check("라이브: 1라운드 정답 판정", page.locator("#stamp").inner_text() == "예언 적중!" and page.locator("#hudRate").inner_text() == "100%")
    check("라이브: 라이브 커뮤니티 댓글 2개", page.locator("#comments .comment").count() == 2)
    check_overflow(page, "live desktop verdict")
    shot(page, "live-verdict")
    check("라이브: 콘솔/페이지 에러 0", len(console_errors) == 0 and len(page_errors) == 0, str((console_errors + page_errors)[:3]))
    check("라이브: 동일 출처 외 요청 0", len(external_requests) == 0, str(external_requests[:3]))
    ctx.close()

    # 모바일 라이브 스모크
    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    mp = mctx.new_page()
    attach(mp, "live-mobile", allowed)
    mp.goto(LIVE_URL, wait_until="load")
    mp.wait_for_function("() => window.__PO_TEST__ !== undefined", timeout=30000)
    mp.wait_for_timeout(300)
    check("라이브 모바일: 시작화면", mp.evaluate("() => window.__PO_TEST__.screen()") == "start")
    check_overflow(mp, "live mobile start")
    shot(mp, "live-mobile")
    mp.locator("#startBtn").click()
    wait_screen(mp, "round")
    check_overflow(mp, "live mobile round")
    mp.locator(".choice").first.click()
    wait_screen(mp, "verdict")
    check_overflow(mp, "live mobile verdict")
    mctx.close()


def main():
    live_only = "--live" in sys.argv
    skip_live = os.environ.get("PO_SKIP_LIVE") == "1" or os.environ.get("PO_LIVE_URL", "") == ""
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--font-render-hinting=none"])
        try:
            if not live_only:
                run_local(browser)
            if not skip_live:
                run_live(browser)
        finally:
            browser.close()

    passed = sum(1 for r in results if r["pass"])
    failed = [r for r in results if not r["pass"]]
    sha = hashlib.sha256(HTML_PATH.read_bytes()).hexdigest()
    summary = {
        "html": str(HTML_PATH),
        "html_bytes": HTML_PATH.stat().st_size,
        "sha256": sha,
        "total": len(results),
        "passed": passed,
        "failed": len(failed),
        "failures": failed,
        "live_url": LIVE_URL if not skip_live else None,
        "screenshots": screenshots,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "external_requests": external_requests,
        "checks": results,
    }
    (HERE / "test-results.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    md = ["# 패치노트 예언자 — E2E 검증 결과", "",
          f"- 결과: **{passed}/{len(results)} 통과** (실패 {len(failed)})",
          f"- HTML: `index.html` · {summary['html_bytes']:,} bytes · SHA-256 `{sha}`",
          f"- 라이브: {summary['live_url'] or '(로컬만)'}", ""]
    if failed:
        md += ["## 실패", ""] + [f"- {r['name']} — {r['detail']}" for r in failed] + [""]
    md += ["## 통과 항목", ""] + [f"- {r['name']}" + (f" — {r['detail']}" if r["detail"] else "") for r in results if r["pass"]] + [""]
    md += ["## 스크린샷", ""] + [f"- `{k}`: {v}" for k, v in screenshots.items()] + [""]
    (HERE / "test-results.md").write_text("\n".join(md), encoding="utf-8")
    print(f"\n==== {passed}/{len(results)} PASSED · failed={len(failed)} · sha256={sha} ====")
    if failed:
        for r in failed:
            print("FAILED:", r["name"], "—", r["detail"])
        sys.exit(1)


if __name__ == "__main__":
    main()
