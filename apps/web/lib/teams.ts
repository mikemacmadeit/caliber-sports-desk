import storedMarks from "./team-marks.json";

export type Club = {
  abbr: string;
  city: string;
  nick: string;
  primary: string;
  secondary: string;
  logo: string;
};

export type ClubOptions = {
  league?: string | null;
  name?: string | null;
};

const NFL = "https://a.espncdn.com/i/teamlogos/nfl/500";
const NCAA = "https://a.espncdn.com/i/teamlogos/ncaa/500";

type StoredMark = {
  abbr: string;
  city: string;
  nick: string;
  primary: string;
  secondary: string;
  logo: string;
};

const STORED = storedMarks as Record<string, StoredMark>;

const NFL_ABBR = new Set([
  "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN", "DET", "GB", "HOU", "IND", "JAX",
  "KC", "LAC", "LAR", "LV", "MIA", "MIN", "NE", "NO", "NYG", "NYJ", "PHI", "PIT", "SEA", "SF", "TB", "TEN", "WAS",
]);

/** Club colors stay on the mark. They are not part of the site palette. */
const CLUBS: Record<string, Club> = {
  KC: { abbr: "KC", city: "Kansas City", nick: "Chiefs", primary: "#E31837", secondary: "#FFB81C", logo: `${NFL}/kc.png` },
  LAR: { abbr: "LAR", city: "Los Angeles", nick: "Rams", primary: "#003594", secondary: "#FFA300", logo: `${NFL}/lar.png` },
  BUF: { abbr: "BUF", city: "Buffalo", nick: "Bills", primary: "#00338D", secondary: "#C60C30", logo: `${NFL}/buf.png` },
  DET: { abbr: "DET", city: "Detroit", nick: "Lions", primary: "#0076B6", secondary: "#B0B7BC", logo: `${NFL}/det.png` },
  GB: { abbr: "GB", city: "Green Bay", nick: "Packers", primary: "#203731", secondary: "#FFB612", logo: `${NFL}/gb.png` },
  PHI: { abbr: "PHI", city: "Philadelphia", nick: "Eagles", primary: "#004C54", secondary: "#A5ACAF", logo: `${NFL}/phi.png` },
  DAL: { abbr: "DAL", city: "Dallas", nick: "Cowboys", primary: "#003594", secondary: "#869397", logo: `${NFL}/dal.png` },
  SF: { abbr: "SF", city: "San Francisco", nick: "49ers", primary: "#AA0000", secondary: "#B3995D", logo: `${NFL}/sf.png` },
  SEA: { abbr: "SEA", city: "Seattle", nick: "Seahawks", primary: "#002244", secondary: "#69BE28", logo: `${NFL}/sea.png` },
  ARI: { abbr: "ARI", city: "Arizona", nick: "Cardinals", primary: "#97233F", secondary: "#000000", logo: `${NFL}/ari.png` },
  ATL: { abbr: "ATL", city: "Atlanta", nick: "Falcons", primary: "#A71930", secondary: "#000000", logo: `${NFL}/atl.png` },
  BAL: { abbr: "BAL", city: "Baltimore", nick: "Ravens", primary: "#241773", secondary: "#9E7C0C", logo: `${NFL}/bal.png` },
  CAR: { abbr: "CAR", city: "Carolina", nick: "Panthers", primary: "#0085CA", secondary: "#101820", logo: `${NFL}/car.png` },
  CHI: { abbr: "CHI", city: "Chicago", nick: "Bears", primary: "#0B162A", secondary: "#C83803", logo: `${NFL}/chi.png` },
  CIN: { abbr: "CIN", city: "Cincinnati", nick: "Bengals", primary: "#FB4F14", secondary: "#000000", logo: `${NFL}/cin.png` },
  CLE: { abbr: "CLE", city: "Cleveland", nick: "Browns", primary: "#311D00", secondary: "#FF3C00", logo: `${NFL}/cle.png` },
  DEN: { abbr: "DEN", city: "Denver", nick: "Broncos", primary: "#FB4F14", secondary: "#002244", logo: `${NFL}/den.png` },
  HOU: { abbr: "HOU", city: "Houston", nick: "Texans", primary: "#03202F", secondary: "#A71930", logo: `${NFL}/hou.png` },
  IND: { abbr: "IND", city: "Indianapolis", nick: "Colts", primary: "#002C5F", secondary: "#A2AAAD", logo: `${NFL}/ind.png` },
  JAX: { abbr: "JAX", city: "Jacksonville", nick: "Jaguars", primary: "#006778", secondary: "#D7A22A", logo: `${NFL}/jax.png` },
  LAC: { abbr: "LAC", city: "Los Angeles", nick: "Chargers", primary: "#0080C6", secondary: "#FFC20E", logo: `${NFL}/lac.png` },
  LV: { abbr: "LV", city: "Las Vegas", nick: "Raiders", primary: "#000000", secondary: "#A5ACAF", logo: `${NFL}/lv.png` },
  MIA: { abbr: "MIA", city: "Miami", nick: "Dolphins", primary: "#008E97", secondary: "#FC4C02", logo: `${NFL}/mia.png` },
  MIN: { abbr: "MIN", city: "Minnesota", nick: "Vikings", primary: "#4F2683", secondary: "#FFC62F", logo: `${NFL}/min.png` },
  NE: { abbr: "NE", city: "New England", nick: "Patriots", primary: "#002244", secondary: "#C60C30", logo: `${NFL}/ne.png` },
  NO: { abbr: "NO", city: "New Orleans", nick: "Saints", primary: "#D3BC8D", secondary: "#101820", logo: `${NFL}/no.png` },
  NYG: { abbr: "NYG", city: "New York", nick: "Giants", primary: "#0B2265", secondary: "#A71930", logo: `${NFL}/nyg.png` },
  NYJ: { abbr: "NYJ", city: "New York", nick: "Jets", primary: "#125740", secondary: "#FFFFFF", logo: `${NFL}/nyj.png` },
  PIT: { abbr: "PIT", city: "Pittsburgh", nick: "Steelers", primary: "#FFB612", secondary: "#101820", logo: `${NFL}/pit.png` },
  TB: { abbr: "TB", city: "Tampa Bay", nick: "Buccaneers", primary: "#D50A0B", secondary: "#FF7900", logo: `${NFL}/tb.png` },
  TEN: { abbr: "TEN", city: "Tennessee", nick: "Titans", primary: "#0C2340", secondary: "#4B92DB", logo: `${NFL}/ten.png` },
  WAS: { abbr: "WAS", city: "Washington", nick: "Commanders", primary: "#5A1414", secondary: "#FFB612", logo: `${NFL}/was.png` },
  OSU: { abbr: "OSU", city: "Ohio State", nick: "Buckeyes", primary: "#BB0000", secondary: "#666666", logo: `${NCAA}/194.png` },
  MICH: { abbr: "MICH", city: "Michigan", nick: "Wolverines", primary: "#00274C", secondary: "#FFCB05", logo: `${NCAA}/130.png` },
  ALA: { abbr: "ALA", city: "Alabama", nick: "Crimson Tide", primary: "#9E1B32", secondary: "#828A8F", logo: `${NCAA}/333.png` },
  LSU: { abbr: "LSU", city: "LSU", nick: "Tigers", primary: "#461D7C", secondary: "#FDD023", logo: `${NCAA}/99.png` },
  ORE: { abbr: "ORE", city: "Oregon", nick: "Ducks", primary: "#154733", secondary: "#FEE123", logo: `${NCAA}/2483.png` },
  WASH: { abbr: "WASH", city: "Washington", nick: "Huskies", primary: "#4B2E83", secondary: "#E8D3A2", logo: `${NCAA}/264.png` },
  UGA: { abbr: "UGA", city: "Georgia", nick: "Bulldogs", primary: "#BA0C2F", secondary: "#000000", logo: `${NCAA}/61.png` },
  TEX: { abbr: "TEX", city: "Texas", nick: "Longhorns", primary: "#BF5700", secondary: "#333F48", logo: `${NCAA}/251.png` },
};

function asClub(row: StoredMark): Club {
  return {
    abbr: row.abbr,
    city: row.city || row.abbr,
    nick: row.nick || row.abbr,
    primary: row.primary || "#2C3848",
    secondary: row.secondary || "#F4F6FB",
    logo: row.logo,
  };
}

function fromStored(name: string | null | undefined): Club | null {
  const row = STORED[(name || "").trim().toLowerCase()];
  if (!row?.logo) return null;
  return asClub(row);
}

/** College clubs indexed by abbreviation. BUF here is the Bulls, not the Bills. */
const FBS_BY_ABBR: Record<string, Club> = {};
const FBS_NAME_LEN: Record<string, number> = {};
for (const [name, row] of Object.entries(STORED)) {
  if (!row.logo || !/\/ncaa\//i.test(row.logo)) continue;
  const abbr = (row.abbr || "").trim().toUpperCase();
  if (!abbr || abbr.includes(" ") || abbr.length > 5) continue;
  const words = name.trim().split(/\s+/).length;
  // Prefer the short school key ("buffalo") over a long formal name when both share an abbr.
  if (!FBS_BY_ABBR[abbr] || words < (FBS_NAME_LEN[abbr] || 99)) {
    FBS_BY_ABBR[abbr] = asClub(row);
    FBS_NAME_LEN[abbr] = words;
  }
}

const ABBR_ALIAS: Record<string, string> = { LA: "LAR", WSH: "WAS", JAC: "JAX" };

function isCollegeLeague(league?: string | null) {
  const value = (league || "").toLowerCase();
  return value === "fbs" || value === "cfb" || value === "ncaa" || value === "college";
}

function isNcaaLogo(url?: string | null) {
  return Boolean(url && /\/ncaa\//i.test(url));
}

function isNflLogo(url?: string | null) {
  return Boolean(url && /\/nfl\//i.test(url));
}

function blankClub(abbr: string): Club {
  return {
    abbr: abbr || "—",
    city: abbr,
    nick: abbr,
    primary: "#2C3848",
    secondary: "#F4F6FB",
    logo: "",
  };
}

export function club(abbr: string | null | undefined, options?: ClubOptions): Club {
  const raw = (abbr || "").toUpperCase();
  const key = ABBR_ALIAS[raw] || raw;
  if (options?.name) {
    const byName = fromStored(options.name) || fromStored(options.name.split(/\s+/)[0]);
    if (byName) return raw ? { ...byName, abbr: raw } : byName;
  }
  if (isCollegeLeague(options?.league)) {
    const fbs = FBS_BY_ABBR[key];
    if (fbs) return raw && raw !== fbs.abbr ? { ...fbs, abbr: raw } : fbs;
    const stored = fromStored(abbr) || fromStored(key);
    if (stored) return stored;
    // Never invent an NFL logo for a college slate. BUF is the Bulls here.
    return blankClub(raw || key);
  }
  const known = CLUBS[key];
  if (known) return raw && raw !== key ? { ...known, abbr: raw } : known;
  const stored = fromStored(abbr) || fromStored(key);
  if (stored) return stored;
  if (NFL_ABBR.has(key)) {
    return {
      abbr: raw || key,
      city: key,
      nick: key,
      primary: "#2C3848",
      secondary: "#F4F6FB",
      logo: `${NFL}/${key.toLowerCase()}.png`,
    };
  }
  return blankClub(key);
}

export type TeamMarkInfo = {
  location?: string | null;
  nick?: string | null;
  primary?: string | null;
  secondary?: string | null;
  logo?: string | null;
};

function freshLogo(url: string | null | undefined, abbr: string) {
  if (!url) return "";
  const canonical = ABBR_ALIAS[(abbr || "").toUpperCase()] || (abbr || "").toUpperCase();
  if (canonical === "LAR" && /\/la\.png(\?|$)/i.test(url)) return url.replace(/la\.png/i, "lar.png");
  return url;
}

function preferNick(given: string | null | undefined, fallback: string) {
  const text = (given || "").trim();
  if (!text || text.length > 18 || text.includes(" ")) return fallback;
  return text;
}

/** A schedule mark carries the school's real colors and logo. The short list is only a fallback. */
export function presentTeam(team: {
  abbreviation: string;
  name?: string;
  mark?: TeamMarkInfo | null;
  league?: string | null;
}): Club {
  const college = isCollegeLeague(team.league) || isNcaaLogo(team.mark?.logo);
  const league = college ? team.league || "fbs" : team.league;
  const base = club(team.abbreviation, { league, name: team.name });
  const key = (team.abbreviation || "").toUpperCase();
  const known = college ? FBS_BY_ABBR[key] : CLUBS[key];
  const mark = team.mark;
  if (mark?.logo || mark?.primary) {
    let logo = freshLogo(mark.logo, team.abbreviation);
    // A college game must not keep an NFL mark for a shared abbreviation like BUF.
    if (college && isNflLogo(logo)) logo = known?.logo || base.logo || "";
    if (!college && isNcaaLogo(logo) && CLUBS[key]?.logo) logo = CLUBS[key].logo;
    return {
      abbr: base.abbr,
      city: mark.location || team.name || known?.city || base.city,
      nick: preferNick(mark.nick, known?.nick || base.nick),
      primary: mark.primary || known?.primary || base.primary,
      secondary: mark.secondary || known?.secondary || base.secondary,
      logo: logo || known?.logo || base.logo,
    };
  }
  if (known) return known;
  if (base.logo) return base;
  return {
    ...base,
    city: team.name || base.city,
  };
}

const NICK_TO_ABBR: Array<[string, string]> = [
  ["49ers", "SF"],
  ["buccaneers", "TB"],
  ["commanders", "WAS"],
  ["cardinals", "ARI"],
  ["seahawks", "SEA"],
  ["steelers", "PIT"],
  ["packers", "GB"],
  ["patriots", "NE"],
  ["chargers", "LAC"],
  ["dolphins", "MIA"],
  ["panthers", "CAR"],
  ["raiders", "LV"],
  ["broncos", "DEN"],
  ["vikings", "MIN"],
  ["falcons", "ATL"],
  ["ravens", "BAL"],
  ["bengals", "CIN"],
  ["browns", "CLE"],
  ["cowboys", "DAL"],
  ["lions", "DET"],
  ["texans", "HOU"],
  ["colts", "IND"],
  ["jaguars", "JAX"],
  ["chiefs", "KC"],
  ["rams", "LAR"],
  ["giants", "NYG"],
  ["jets", "NYJ"],
  ["eagles", "PHI"],
  ["saints", "NO"],
  ["bills", "BUF"],
  ["bears", "CHI"],
  ["titans", "TEN"],
  ["washington", "WAS"],
];

/** A short name for a ticket. Known clubs use the mascot. Everyone else keeps the school name. */
export function ticketName(name: string | null | undefined): string {
  const text = (name || "").trim();
  if (!text) return "";
  const lower = text.toLowerCase();
  for (const [nick] of NICK_TO_ABBR) {
    if (lower.endsWith(nick)) return nick.replace(/(^|\s)\w/g, (letter) => letter.toUpperCase());
  }
  return text;
}

/** A schedule name is enough for a club color when the card has no abbreviation. */
export function clubFromName(name: string | null | undefined, options?: ClubOptions): Club {
  const stored = fromStored(name);
  if (stored) return stored;
  if (isCollegeLeague(options?.league)) {
    const head = fromStored((name || "").trim().split(/\s+/)[0]);
    if (head && isNcaaLogo(head.logo)) return head;
  }
  const text = (name || "").toLowerCase();
  for (const [nick, abbr] of NICK_TO_ABBR) {
    if (text.endsWith(nick)) return club(abbr, options);
  }
  return tinted(name || "Club");
}

function tinted(name: string): Club {
  let hash = 0;
  for (const ch of name) hash = (hash * 33 + ch.charCodeAt(0)) >>> 0;
  const hue = hash % 360;
  const letters = name
    .split(/\s+/)
    .map((word) => word[0] || "")
    .join("")
    .slice(0, 3)
    .toUpperCase();
  return {
    abbr: letters || "—",
    city: name,
    nick: name,
    primary: `hsl(${hue} 58% 42%)`,
    secondary: `hsl(${(hue + 36) % 360} 72% 62%)`,
    logo: "",
  };
}
