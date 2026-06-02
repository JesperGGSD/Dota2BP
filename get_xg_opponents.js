const BASE = "https://api.opendota.com/api";

async function getXGOpponentsLast100() {
  // 1. 获取所有职业队伍
  const teamsResponse = await fetch(`${BASE}/teams`);
  const teams = await teamsResponse.json();

  // 2. 找 XG 队伍
  const xg = teams.find(t =>
    t.tag === "XG" ||
    t.name?.toLowerCase().includes("xtreme gaming")
  );

  if (!xg) {
    throw new Error("未找到 XG 队伍，请检查 tag/name，或手动指定 team_id");
  }

  console.log("找到 XG：", xg);

  // 3. 获取 XG 的比赛列表
  const matchesResponse = await fetch(`${BASE}/teams/${xg.team_id}/matches`);
  const matches = await matchesResponse.json();

  // 4. 取最近 100 场
  const recent100 = matches
    .sort((a, b) => b.start_time - a.start_time)
    .slice(0, 100);

  // 5. 对手去重
  const opponentMap = new Map();

  for (const match of recent100) {
    if (!match.opposing_team_id) continue;

    opponentMap.set(match.opposing_team_id, {
      team_id: match.opposing_team_id,
      name: match.opposing_team_name,
    });
  }

  const result = {
    xg_team_id: xg.team_id,
    xg_name: xg.name,
    xg_tag: xg.tag,
    match_count: recent100.length,
    opponent_count: opponentMap.size,
    opponents: [...opponentMap.values()],
  };

  console.log(JSON.stringify(result, null, 2));
}

getXGOpponentsLast100().catch(error => {
  console.error("执行失败：", error.message);
});