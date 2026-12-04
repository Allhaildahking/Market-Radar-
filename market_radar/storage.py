import sqlite3,json
from pathlib import Path
from datetime import datetime,timezone
class Store:
 def __init__(self,path):
  Path(path).parent.mkdir(parents=True,exist_ok=True);self.db=sqlite3.connect(path,check_same_thread=False)
  self.db.execute("CREATE TABLE IF NOT EXISTS seen (item_id TEXT PRIMARY KEY,source TEXT NOT NULL,title TEXT NOT NULL,link TEXT NOT NULL,published TEXT,detected TEXT NOT NULL,alert_level TEXT NOT NULL,payload TEXT)")
  cols=[r[1] for r in self.db.execute("PRAGMA table_info(seen)")]
  if "payload" not in cols:self.db.execute("ALTER TABLE seen ADD COLUMN payload TEXT")
  self.db.execute("CREATE TABLE IF NOT EXISTS source_state (source TEXT PRIMARY KEY,etag TEXT,modified TEXT,last_checked TEXT,last_success TEXT,last_error TEXT)")
  self.db.commit()
 def has_seen(self,item_id):return self.db.execute("SELECT 1 FROM seen WHERE item_id=?",(item_id,)).fetchone() is not None
 def save_item(self,item):
  self.db.execute("INSERT OR IGNORE INTO seen (item_id,source,title,link,published,detected,alert_level,payload) VALUES (?,?,?,?,?,?,?,?)",(item["id"],item["source"],item["title"],item["link"],item.get("published"),item["detected"],item["level"],json.dumps(item)))
  self.db.commit()
 def update_item(self,item):
  self.db.execute("UPDATE seen SET payload=? WHERE item_id=?",(json.dumps(item),item["id"]))
  self.db.commit()
 def latest_items(self,limit=50):
  rows=self.db.execute("SELECT payload FROM seen WHERE payload IS NOT NULL ORDER BY detected DESC LIMIT ?",(limit,)).fetchall()
  return [json.loads(r[0]) for r in rows]
 def source_headers(self,source):
  row=self.db.execute("SELECT etag,modified FROM source_state WHERE source=?",(source,)).fetchone()
  if not row:return {}
  return {k:v for k,v in (("If-None-Match",row[0]),("If-Modified-Since",row[1])) if v}
 def update_source(self,source,etag=None,modified=None,error=None,success=False):
  now=datetime.now(timezone.utc).isoformat()
  self.db.execute("""INSERT INTO source_state(source,etag,modified,last_checked,last_success,last_error) VALUES(?,?,?,?,?,?)
  ON CONFLICT(source) DO UPDATE SET etag=COALESCE(excluded.etag,source_state.etag),modified=COALESCE(excluded.modified,source_state.modified),last_checked=excluded.last_checked,last_success=CASE WHEN ? THEN excluded.last_success ELSE source_state.last_success END,last_error=excluded.last_error""",(source,etag,modified,now,now if success else None,error,int(success)))
  self.db.commit()
 def close(self):self.db.close()
