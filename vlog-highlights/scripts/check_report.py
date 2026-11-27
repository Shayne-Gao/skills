"""Browser acceptance checks for the offline report, without cloud or source writes."""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000}, accept_downloads=True)
        errors, network = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: network.append(request.url)
                if request.url.startswith(("http://", "https://")) else None)
        page.route("http://**/*", lambda route: route.abort())
        page.route("https://**/*", lambda route: route.abort())
        page.goto(args.html.resolve().as_uri())
        page.locator("#reviewPanel").wait_for()
        assert page.locator(".review-card").count() == 18
        assert page.locator(".highlight-item").count() == 10
        assert page.locator(".review-card[data-verdict='unassessed']").count() == 7
        assert page.locator(".review-card[data-verdict='none']").count() == 1
        assert page.locator(".review-card[data-verdict='partial']").count() == 1
        assert all(value is None for value in page.locator(".card-tools").evaluate_all(
            "elements => elements.map(element => element.getAttribute('open'))"))
        card = page.locator(".review-card").first
        assert card.locator(".source-filename").inner_text() == "03b965a72e0f6bbf94739b1baae10998.mp4"
        card.get_by_role("button", name="播放完整素材", exact=True).click()
        page.wait_for_function("document.querySelector('.review-card video').currentTime > .1")
        page.evaluate("document.querySelector('.review-card video').pause()")
        assert page.evaluate("Math.abs(document.querySelector('.review-card video').duration - 5.2666667) < .3")
        card.locator(".card-tools summary").click()
        card.locator(".card-tools table").wait_for()
        assert card.locator(".card-tools tbody tr").count() == 9
        card.get_by_role("button", name="YOLO 物体 帧级详情", exact=True).click()
        assert "tool=yolo" in page.url and "view=all" in page.url
        assert page.locator("#sceneToolTable tbody tr").count() == 9
        assert page.locator("#toolDetails tbody tr").count() == 9
        assert page.locator("#localMetrics .metric").count() == 4
        assert "未知" not in page.locator("#localMetrics").inner_text()
        assert "读取请求被工具拒绝" in page.locator("#visionStatus").inner_text()
        assert page.locator("#visionOpinion").count() == 0
        assert page.locator("#ruleSettings").get_attribute("open") is None
        assert page.evaluate("rows.filter(r=>r.missing.length).every(r=>r.score===null)")
        assert "运行成功" in page.locator("#sceneToolTable tr[data-tool='places']").inner_text()
        assert "365" in page.locator("#sceneToolTable tr[data-tool='places']").inner_text()
        page.go_back()
        page.locator("#reviewPanel").wait_for()
        rejected_id = page.locator(".highlight-item").first.get_attribute("data-clip")
        page.locator(f"button[data-decision='{rejected_id}']").click()
        page.locator("#playMontage").click()
        assert page.locator("#montageList button").count() == 9
        assert page.evaluate("montageQueue.every(row=>row.id !== " + json.dumps(rejected_id) + ")")
        page.locator("#closeMontage").click()
        page.locator(f"button[data-decision='{rejected_id}']").click()
        page.evaluate("""() => {
            window.playlistEvidence = [];
            const video = document.getElementById('montagePlayer');
            video.muted = true;
            video.addEventListener('playing', () => {
                const row = montageQueue[montageIndex];
                window.playlistEvidence.push({index: montageIndex, video: row.video,
                    time: video.currentTime, start: row.start, end: row.end});
            });
        }""")
        page.locator("#playMontage").click()
        assert page.locator("#montageList button").count() == 10
        page.wait_for_function("montageFinished", timeout=90000)
        playlist = page.evaluate("""() => ({events: window.playlistEvidence,
            total: montageTotal(), finished: montageFinished,
            paused: document.getElementById('montagePlayer').paused,
            progress: Number(document.getElementById('montageSeek').value)})""")
        assert sorted({event["index"] for event in playlist["events"]}) == list(range(10))
        assert all(event["start"] - .1 <= event["time"] <= event["end"] + .1
                   for event in playlist["events"])
        assert playlist["paused"] and abs(playlist["progress"] - playlist["total"]) < .1
        page.locator("#montageToggle").click()
        page.wait_for_function("montageIndex === 0 && !montageAdvancing && !document.getElementById('montagePlayer').paused")
        page.locator("#montageToggle").click()
        page.locator("#montageSeek").focus()
        page.keyboard.press("End")
        page.wait_for_function("montageIndex === 9 && !montageAdvancing")
        assert page.evaluate("document.getElementById('montagePlayer').paused")
        page.locator("#montagePrev").click()
        page.wait_for_function("montageIndex === 8 && !montageAdvancing")
        page.locator("#montageNext").click()
        page.wait_for_function("montageIndex === 9 && !montageAdvancing")
        page.locator("#closeMontage").click()
        assert page.evaluate("document.getElementById('montagePlayer').paused")
        page.locator("#all").click()
        page.locator(".scene").first.wait_for()
        assert page.locator(".scene").count() == 39
        assert page.locator("#videoFilter option").count() == 19
        assert page.locator("#stats").inner_text().split()[0] == "18"
        page.locator("#sheets").click()
        assert page.locator(".sheet-card").count() == 39
        assert page.locator("#sheetsPanel h3").count() == 18
        image_sizes = page.evaluate("""async () => {
            const images = [...document.querySelectorAll('.sheet-card img')];
            for (const image of images) {
                image.loading = 'eager';
                await image.decode();
            }
            return images.map(image => [image.naturalWidth, image.naturalHeight]);
        }""")
        assert all(size == [960, 1032] for size in image_sizes)
        page.locator(".sheet-card button").first.click()
        assert page.locator("#sheetDialog").is_visible()
        page.wait_for_function("document.getElementById('sheetLarge').naturalWidth === 960")
        page.locator("#closeSheet").click()
        page.locator("#all").click()
        assert "拼图已生成" in page.locator("#detail .description").inner_text()
        page.locator("#table").click()
        assert page.locator("#tablePanel tbody tr").count() == 39
        assert "本地 NIMA" in page.locator("#tablePanel thead").inner_text()
        assert "动作清晰度" not in page.locator("#tablePanel thead").inner_text()
        page.locator("#best").click()
        highlights = page.locator(".scene").count()
        assert highlights > 0
        assert page.locator("#visionOpinion").count() == 1
        page.locator("#visionOpinion summary").click()
        assert "不来自 CLIP" in page.locator("#visionOpinion").inner_text()
        page.wait_for_function("document.querySelector('#detail video').readyState >= 1")
        assert page.evaluate("getComputedStyle(document.querySelector('#detail video')).objectFit") == "contain"
        page.locator("#detail .primary").click()
        page.wait_for_function("document.querySelector('#detail video').currentTime > .1")
        page.wait_for_function("document.querySelector('#detail video').paused", timeout=12000)
        checked = page.evaluate("""() => {
            const v=document.querySelector('#detail video');
            return {time:v.currentTime,duration:v.duration,width:v.videoWidth,height:v.videoHeight};
        }""")
        assert checked["width"] > 0 and checked["height"] > 0
        page.locator("#all").click()
        page.locator("#search").fill("不存在的素材-search-fixture")
        assert page.locator(".scene").count() == 0
        page.locator("#search").fill("")
        page.locator("#search").fill("素材08")
        assert page.locator(".scene").count() == 2
        page.locator("#search").fill("")
        for value, expected in (("missing_caption", 18), ("no_faces", 33),
                                ("transcript", 14), ("no_audio", 3), ("local_problem", 0)):
            page.locator("#resultFilter").select_option(value)
            assert page.locator(".scene").count() == expected, (value, expected)
        page.locator("#resultFilter").select_option("")
        page.locator("#ruleSettings summary").click()
        page.locator("#wa").fill("0")
        page.locator("#wd").fill("0")
        page.locator("#threshold").fill("0")
        page.locator("#recalculate").click()
        assert page.locator("#status").inner_text().startswith("39")
        page.locator("#wa").fill("2")
        page.locator("#wd").fill("1")
        page.locator("#threshold").fill(".65")
        page.locator("#recalculate").click()
        page.locator("#best").click()
        first_id = page.evaluate("selected")
        page.locator("#detail .actions button").nth(2).click()
        page.locator(".scene").nth(1).click()
        page.locator("#detail .actions button").nth(2).click()
        assert page.locator("#compare").is_visible()
        assert page.locator("#compare video").count() == 2
        page.locator("#closeCompare").click()
        with page.expect_download() as download:
            page.locator("#export").click()
        downloaded = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
        assert len(downloaded["clips"]) == highlights
        assert all(r["start"] < r["end"] and r["end"] - r["start"] <= 4.001
                   for r in downloaded["clips"])
        for viewport in ({"width": 1600, "height": 1000}, {"width": 430, "height": 900}):
            page.set_viewport_size(viewport)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if args.screenshot:
            page.set_viewport_size({"width": 1600, "height": 1000})
            page.locator("#review").click()
            page.locator("#resultFilter").select_option("highlight")
            page.screenshot(path=str(args.screenshot))
        assert not errors, errors
        assert not network, network
        print(json.dumps({"status": "PASS", "scenes": 39, "videos": 18,
                          "highlight_suggestions": highlights, "offline_network_requests": len(network),
                          "valid_contact_sheets": len(image_sizes),
                          "playlist_clips_played": len({event["index"] for event in playlist["events"]}),
                          "playlist_total_seconds": round(playlist["total"], 2),
                          "playback": checked, "checks": ["all_contact_sheets", "sheet_lightbox",
                          "conclusions_first_waterfall", "source_video_identity", "full_source_preview",
                          "collapsed_tool_evidence", "review_exclusion", "all_highlights_continuous_play",
                          "aggregate_seek", "playlist_previous_next", "close_stops_playlist",
                          "tool_coverage", "human_readable_tool_results", "two_level_routes",
                          "local_vs_subjective_score_provenance", "refused_requests_not_queued",
                          "no_partial_composite_scores", "collapsed_recommendation_rules",
                          "browser_back", "negative_result_filters", "expanded_search",
                          "separate_image_and_description_status", "wide_layout", "mobile_layout",
                          "all_scenes", "comparison_table", "highlight_filter", "local_rescoring",
                          "range_playback", "side_by_side", "json_export"]}))
        browser.close()


if __name__ == "__main__":
    main()
