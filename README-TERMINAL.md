# Market Radar Terminal — Foundation milestone

This branch adds the first Next.js terminal interface alongside the existing Python RSS collector.

## Run the interface

- Node.js 20+
- `npm install`
- `npm run dev`
- Open `http://localhost:3000`

## Included in this milestone

- Persistent terminal shell and grouped sidebar navigation
- Dense News Terminal stream with category filters, search, importance threshold and Latest/Top sorting
- Story detail drawer and bookmark interaction
- Custom-feed creation modal (local UI state; query execution is not connected yet)
- Embedded Economic Calendar panel and mobile News/Calendar switch
- Dark/light theme toggle
- Responsive desktop and mobile layouts
- Clear demo-mode and sample-data labels

## Data integrity

The stories and calendar rows currently shown in the interface are **illustrative sample records**. They are not live market news, actual economic releases, or trading data. The existing Python collector remains the actual RSS ingestion foundation. This interface does not claim a live WebSocket connection.

## Next integration milestones

1. Expose the collector's persisted stories through a read-only backend endpoint.
2. Add server-sent events or WebSocket distribution with reconnect/backoff.
3. Add official-source and exchange-native adapters where access is permitted.
4. Persist custom feeds, bookmarks and preferences.
5. Implement the calendar, releases, liquidation and tracker modules with real data sources.
