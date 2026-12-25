//! 剪枝大文件扫描（对应 Python 版 cleanup.find_large_files 的算法）
//!
//! 1) 多线程 scandir 遍历；
//! 2) 进子目录前先查「目录大小缓存」——上次量过且 < 阈值 → 整棵剪掉；
//! 3) 遍历时累计每个目录的文件大小合计，扫完自底向上汇总出目录总大小写回缓存；
//! 4) 第二次开始只往大目录里钻，快很多。

use std::collections::HashMap;
use std::fs;
use std::path::Path;
use std::sync::{Arc, Condvar, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

const MIN_CACHE_SIZE: u64 = 1024 * 1024; // 只缓存 >=1MB 的目录
const CACHE_TTL: u64 = 3600; // 1 小时
const SKIP: &[&str] = &["$recycle.bin", "system volume information", "winsxs", "windows.old"];

fn cache_path() -> String {
    let base = std::env::var("LOCALAPPDATA").unwrap_or_else(|_| ".".into());
    format!("{}\\opsbox\\dirsize_cache.tsv", base)
}

fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

fn load_cache() -> HashMap<String, (u64, u64)> {
    let mut map = HashMap::new();
    if let Ok(text) = fs::read_to_string(cache_path()) {
        for line in text.lines() {
            let mut it = line.splitn(3, '\t');
            if let (Some(s), Some(t), Some(p)) = (it.next(), it.next(), it.next()) {
                if let (Ok(sz), Ok(ts)) = (s.parse::<u64>(), t.parse::<u64>()) {
                    map.insert(p.to_string(), (sz, ts));
                }
            }
        }
    }
    map
}

fn save_cache(map: &HashMap<String, (u64, u64)>) {
    let path = cache_path();
    if let Some(dir) = Path::new(&path).parent() {
        let _ = fs::create_dir_all(dir);
    }
    let mut out = String::new();
    for (k, (sz, ts)) in map {
        out.push_str(&format!("{}\t{}\t{}\n", sz, ts, k));
    }
    let _ = fs::write(path, out);
}

pub struct ScanResult {
    pub files: Vec<(u64, String)>,
    pub scanned_dirs: u64,
    pub pruned_dirs: u64,
    pub scanned_files: u64,
    pub elapsed: f64,
}

struct State {
    queue: Vec<String>,
    active: usize,
}

pub fn find_large_files(root: &str, min_size: u64, limit: usize, use_cache: bool) -> ScanResult {
    let start = std::time::Instant::now();
    let cache = Arc::new(if use_cache { load_cache() } else { HashMap::new() });
    let now_ts = now();

    let shared = Arc::new((Mutex::new(State { queue: vec![root.to_string()], active: 0 }),
                           Condvar::new()));
    let found: Arc<Mutex<Vec<(u64, String)>>> = Arc::new(Mutex::new(Vec::new()));
    let own: Arc<Mutex<HashMap<String, u64>>> = Arc::new(Mutex::new(HashMap::new()));
    let stats: Arc<Mutex<(u64, u64, u64)>> = Arc::new(Mutex::new((0, 0, 0))); // dirs, pruned, files

    let workers = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4).clamp(4, 12);
    let mut handles = Vec::new();

    for _ in 0..workers {
        let shared = shared.clone();
        let found = found.clone();
        let own = own.clone();
        let cache = cache.clone();
        let stats = stats.clone();

        handles.push(std::thread::spawn(move || loop {
            // ---- 取任务（队列空 + 没有活跃 worker → 退出）----
            let dir = {
                let (lock, cv) = &*shared;
                let mut st = lock.lock().unwrap();
                loop {
                    if let Some(d) = st.queue.pop() {
                        st.active += 1;
                        break Some(d);
                    }
                    if st.active == 0 {
                        break None;
                    }
                    st = cv.wait(st).unwrap();
                }
            };
            let dir = match dir {
                Some(d) => d,
                None => return,
            };

            // ---- 扫描这个目录 ----
            let mut total: u64 = 0;
            if let Ok(rd) = fs::read_dir(&dir) {
                for entry in rd.flatten() {
                    let path = entry.path();
                    let meta = match entry.metadata() {
                        Ok(m) => m,
                        Err(_) => continue,
                    };
                    let pstr = path.to_string_lossy().to_string();
                    if meta.is_dir() {
                        let low = path
                            .file_name()
                            .map(|n| n.to_string_lossy().to_lowercase())
                            .unwrap_or_default();
                        if SKIP.contains(&low.as_str()) {
                            continue;
                        }
                        if use_cache {
                            if let Some((sz, ts)) = cache.get(&pstr) {
                                if now_ts.saturating_sub(*ts) < CACHE_TTL && *sz < min_size {
                                    stats.lock().unwrap().1 += 1; // 剪枝
                                    continue;
                                }
                            }
                        }
                        let (lock, cv) = &*shared;
                        lock.lock().unwrap().queue.push(pstr);
                        cv.notify_one();
                    } else {
                        stats.lock().unwrap().2 += 1;
                        let size = meta.len();
                        total += size;
                        if size >= min_size {
                            found.lock().unwrap().push((size, pstr));
                        }
                    }
                }
            }
            own.lock().unwrap().insert(dir, total);
            stats.lock().unwrap().0 += 1;

            // ---- 收工 ----
            let (lock, cv) = &*shared;
            let mut st = lock.lock().unwrap();
            st.active -= 1;
            if st.queue.is_empty() {
                cv.notify_all();
            }
        }));
    }

    for h in handles {
        let _ = h.join();
    }

    // 自底向上汇总目录总大小（用来写缓存，下次扫描可以直接剪枝）
    let own_map = own.lock().unwrap().clone();
    let mut sub: HashMap<String, u64> = own_map.clone();
    let mut keys: Vec<String> = own_map.keys().cloned().collect();
    keys.sort_by_key(|k| std::cmp::Reverse(k.len()));
    for k in &keys {
        if let Some(idx) = k.rfind(['\\', '/']) {
            let parent = &k[..idx];
            if let Some(v) = sub.get(k).copied() {
                if let Some(pv) = sub.get_mut(parent) {
                    *pv += v;
                }
            }
        }
    }

    if use_cache {
        let mut new_cache = (*cache).clone();
        for (k, v) in &sub {
            if *v >= MIN_CACHE_SIZE {
                new_cache.insert(k.clone(), (*v, now_ts));
            }
        }
        save_cache(&new_cache);
    }

    let mut files = found.lock().unwrap().clone();
    files.sort_by(|a, b| b.0.cmp(&a.0));
    files.truncate(limit);

    let st = *stats.lock().unwrap();
    ScanResult {
        files,
        scanned_dirs: st.0,
        pruned_dirs: st.1,
        scanned_files: st.2,
        elapsed: start.elapsed().as_secs_f64(),
    }
}
