type StoryLike = {
  headline?: string;
  source?: string;
  category?: string;
  summary?: string;
  author?: string;
  tickers?: string[];
};

function tokenize(query: string): string[] {
  return query.match(/"[^"]*"|'[^']*'|\\(|\\)|\\bAND\\b|\\bOR\\b|[^\\s()]+/gi) || [];
}

export function matchesFeedQuery(story: StoryLike, query: string): boolean {
  const tokens = tokenize(query);
  if (!tokens.length) return true;

  const searchableText = [
    story.headline, story.source, story.category, story.summary, story.author,
    ...(story.tickers || []),
  ].filter(Boolean).join(" ").toLowerCase();

  let cursor = 0;
  const matchesTerm = (raw: string) =>
    searchableText.includes(raw.replace(/^["']|["']$/g, "").toLowerCase());

  const parsePrimary = (): boolean => {
    const token = tokens[cursor++];
    if (token === "(") {
      const value = parseOr();
      if (tokens[cursor] === ")") cursor++;
      return value;
    }
    if (!token || token === ")") return false;
    return matchesTerm(token);
  };

  const parseAnd = (): boolean => {
    let value = parsePrimary();
    while (tokens[cursor]?.toUpperCase() === "AND") {
      cursor++;
      const right = parsePrimary();
      value = value && right;
    }
    return value;
  };

  const parseOr = (): boolean => {
    let value = parseAnd();
    while (tokens[cursor]?.toUpperCase() === "OR") {
      cursor++;
      const right = parseAnd();
      value = value || right;
    }
    return value;
  };

  try {
    const result = parseOr();
    return cursor === tokens.length && result;
  } catch {
    return false;
  }
}
