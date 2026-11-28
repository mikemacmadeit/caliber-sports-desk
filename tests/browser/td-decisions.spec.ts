import { test, expect } from "@playwright/test";

for (const retainForecast of [false, true]) {
test(retainForecast ? "v8 retains the main forecast with a separate explained research challenger" : "college research keeps its identity, saved evidence and approved returns separate", async ({ page }) => {
  const favorite = {player_id:"favorite", name:"Favorite Back", team:"BWA", position:"RB", probability:.72, american:-250};
  const research = {player_id:"research", name:"Research Receiver", team:"BWH", position:"WR", probability:.46, american:160,
    bookmaker:"Saved book", source_at:"2099-01-02T16:00:00Z", bet_qualified:false, price_supported:true,
    research_basis:"point_estimate", research_provisional:true, research_eligible:true, evidence_tier:"historical_supported",
    stress_low:null, stress_high:null, minimum_american:null, price_status:"unvalidated_point_value",
    qualification_blockers:["A validated FBS scenario is unavailable"], main_risk:"Current availability still needs confirmation."};
  const customer = {version:"customer_td_v3", label:"Research pick", chance:"46% estimated scoring chance",
    why:"He averaged five receptions across two complete recent team games.",
    matchup:"The saved prior sample measured two targets inside the 20 per game; exact recent game identities are unavailable.",
    evidence:[], main_risk:research.main_risk, caution:research.main_risk,
    price:"The saved +160 price is an unvalidated point-estimate comparison.",
    research_note:"Research only; not an approved bet.", comparison:null,
    structured_evidence:{facts:[{kind:"scoring_area", text:"Measured 2.0 targets inside the 20 per game.",
      source:"Saved college play-by-play", window:"Four prior appearances"}]}};
  const row = {game_id:"browser-td-game", league_id:"fbs", player_id:"research", player_name:"Research Receiver", position:"WR", team:"BWH",
    home_abbr:"BWH", away_abbr:"BWA", kickoff_utc:"2099-01-02T18:00:00Z", game_status:"scheduled", result:"pending", retrospective:false,
    forecast:{p_estimate:.46,data_cutoff:"2099-01-02T16:00:00Z"}, book_price:160, bookmaker:"Saved book", source_timestamp:"2099-01-02T16:00:00Z",
    decision:{version:"scoring_case_v7", selection_kind:"research_candidate", selected:research, research_candidate:research,
      recommended_bet:null, most_likely:favorite, value_candidate:null, alternatives:[],
      no_bet_reason:"The college probability range has not passed validation.",
      most_likely_comparison:{player_id:"favorite",name:"Favorite Back",reason:"price",text:"Favorite Back has a higher chance, but the saved price does not support his research case."}},
    desk_analysis:{scouting_report:{customer,role:[],matchup:[],game_script:[],checks:[],gaps:[],alternatives:[],sources:[],
      comparison:"Saved comparison",price:{fair_american:117,american:160,break_even:1/2.6,estimated_edge:.46-1/2.6,note:"Unvalidated"}}}};
  const baseline = {...row,player_id:"favorite",player_name:"Favorite Back",position:"RB",team:"BWA",book_price:-250,
    forecast:{...row.forecast,p_estimate:.72},
    decision:{...row.decision,version:"scoring_case_v8",selection_kind:"forecast_only",selected:favorite,
      most_likely_comparison:null,value_candidate:{...research,customer:{...customer,label:"Research alternative",
        comparison:{heading:"Why Favorite Back remains the main choice",
          text:"The research alternative has not demonstrated an improvement on untouched pregame decisions."}}}},
    desk_analysis:{scouting_report:{...row.desk_analysis.scouting_report,customer:{...customer,label:"Scorer forecast",
      chance:"72% estimated scoring chance",why:"He handled repeated carries inside the five in the latest two team games.",
      matchup:"The opponent benchmark does not establish an additional advantage.",
      main_risk:"The scoring estimate still needs calibration.",caution:"No approved bet is attached to this forecast.",
      structured_evidence:{facts:[]}}}}};
  const served = retainForecast ? baseline : row;
  const record = {wins:0,losses:0,pending:0,hypothetical_unit_profit:null,roi:null,total_staked:0,max_drawdown:null};
  let detailRequests = 0;
  await page.route("**/api/backend/v1/anytime-td/replay?**", async route => {
    const url = new URL(route.request().url());
    if (url.searchParams.has("game_id")) detailRequests++;
    await route.fulfill({contentType:"application/json",body:JSON.stringify({rows:[served],decision_record:{recommended_bet:record,
      research_candidate:{wins:99,losses:0,pending:0,hypothetical_unit_profit:999,roi:9,total_staked:99,max_drawdown:0}}})});
  });
  await page.goto("/anytime-td?league=fbs&date=2099-01-02");
  // A tab becoming visible triggers the normal card refresh after server rendering.
  await expect(page.getByText(/Picks not published yet|Anytime touchdown picks/).first()).toBeVisible();
  const card = page.locator("article").filter({has:page.getByRole("link",{name:served.player_name,exact:true})});
  await expect.poll(async () => {
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    return card.count();
  }).toBe(1);
  await expect(card).toBeVisible();
  if (retainForecast) {
    await expect(card.getByText("Scorer forecast",{exact:true})).toBeVisible();
    await expect(card.getByText("Research pick",{exact:true})).toHaveCount(0);
    await expect(card).toContainText("72%");
    await expect(card).toContainText("-250");
    await expect(card).toContainText("original scorer forecast is retained");
    const alternative = card.getByRole("region",{name:"Scorer and price decision"});
    await expect(alternative).toContainText("Research alternative");
    await expect(alternative).toContainText("Research Receiver");
    await expect(alternative).toContainText("46%");
    await expect(alternative).toContainText("+160");
    await expect(alternative).toContainText("Playing status or current role still needs confirmation");
  } else {
    await expect(card.getByText("Research pick",{exact:true})).toBeVisible();
    await expect(card).toContainText("Most likely scorer: Favorite Back");
    await expect(card).toContainText("Current availability still needs confirmation");
  }
  await expect(card).toContainText("46%");
  await expect(card).toContainText("+160");
  await expect(card).toContainText("No qualifying bet");
  await expect(card).toContainText("point-estimate price comparison is unvalidated");
  await expect(card.getByText("Recommended bet",{exact:true})).toHaveCount(0);
  await card.getByText("More analysis",{exact:true}).click();
  await expect(card.getByLabel("Saved source facts")).toContainText("Saved college play-by-play");
  await expect(card.getByLabel("Saved source facts")).toContainText("Four prior appearances");
  if (retainForecast) {
    await expect(card.getByRole("heading",{name:"Why Favorite Back remains the main choice"})).toBeVisible();
    await expect(card.getByRole("heading",{name:"Why Research Receiver over Favorite Back?"})).toHaveCount(0);
  }
  expect(detailRequests).toBe(1);
  const returns = page.getByRole("region",{name:"Qualified recommendation returns"});
  await expect(returns).toContainText("0 wins");
  await expect(returns).not.toContainText("999");
  await expect(returns).toContainText("Research picks, scorer forecasts, and past-game reruns are excluded");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth+1)).toBe(true);
});
}
