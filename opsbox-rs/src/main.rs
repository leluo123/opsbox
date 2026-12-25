//! opsbox-rs —— opsbox 运维工具箱的 Rust 版
//! 特点：零外部依赖（只用 std + Win32 FFI）、所有外部命令都走静默窗口（CREATE_NO_WINDOW）

mod proc;
mod scan;

use std::env;

// ---------------------------------------------------------------- Win32 FFI
#[repr(C)]
struct MemoryStatusEx {
    dw_length: u32,
    dw_memory_load: u32,
    ull_total_phys: u64,
    ull_avail_phys: u64,
    ull_total_page: u64,
    ull_avail_page: u64,
    ull_total_virt: u64,
    ull_avail_virt: u64,
    ull_avail_ext: u64,
}

#[link(name = "kernel32")]
extern "system" {
    fn GlobalMemoryStatusEx(buf: *mut MemoryStatusEx) -> i32;
    fn GetTickCount64() -> u64;
    fn GetLogicalDrives() -> u32;
    fn GetDiskFreeSpaceExW(
        dir: *const u16,
        free_avail: *mut u64,
        total: *mut u64,
        free_total: *mut u64,
    ) -> i32;
}

fn mem_status() -> (u64, u64, u64) {
    let mut m = MemoryStatusEx {
        dw_length: std::mem::size_of::<MemoryStatusEx>() as u32,
        dw_memory_load: 0,
        ull_total_phys: 0,
        ull_avail_phys: 0,
        ull_total_page: 0,
        ull_avail_page: 0,
        ull_total_virt: 0,
        ull_avail_virt: 0,
        ull_avail_ext: 0,
    };
    unsafe {
        GlobalMemoryStatusEx(&mut m);
    }
    (m.ull_total_phys, m.ull_total_phys - m.ull_avail_phys, m.dw_memory_load as u64)
}

fn disk_info(letter: char) -> Option<(u64, u64, u64)> {
    let wide: Vec<u16> = format!("{}:\\", letter).encode_utf16().chain(std::iter::once(0)).collect();
    let (mut avail, mut total, mut free) = (0u64, 0u64, 0u64);
    let ok = unsafe { GetDiskFreeSpaceExW(wide.as_ptr(), &mut avail, &mut total, &mut free) };
    if ok == 0 || total == 0 {
        None
    } else {
        Some((total, total - free, free))
    }
}

fn human(n: u64) -> String {
    let units = ["B", "KB", "MB", "GB", "TB"];
    let mut v = n as f64;
    let mut i = 0;
    while v >= 1024.0 && i < units.len() - 1 {
        v /= 1024.0;
        i += 1;
    }
    if i == 0 {
        format!("{} {}", n, units[0])
    } else {
        format!("{:.1} {}", v, units[i])
    }
}

fn human_secs(sec: u64) -> String {
    let (d, r) = (sec / 86400, sec % 86400);
    let (h, r) = (r / 3600, r % 3600);
    let (m, s) = (r / 60, r % 60);
    if d > 0 {
        format!("{}天{}小时{}分{}秒", d, h, m, s)
    } else if h > 0 {
        format!("{}小时{}分{}秒", h, m, s)
    } else {
        format!("{}分{}秒", m, s)
    }
}

// ---------------------------------------------------------------- sysinfo
fn cmd_sysinfo() -> i32 {
    let host = env::var("COMPUTERNAME").unwrap_or_default();
    let user = env::var("USERNAME").unwrap_or_default();
    let cpus = env::var("NUMBER_OF_PROCESSORS").unwrap_or_default();
    let cpu = env::var("PROCESSOR_IDENTIFIER").unwrap_or_default();
    let (_c, ver, _t) = proc::run(proc::Shell::Cmd, "ver", 10);

    println!("主机名    : {}", host);
    println!("用户      : {}", user);
    println!("处理器    : {}  ({} 逻辑核)", cpu.trim(), cpus);
    println!("系统      : {}", ver.trim().replace('\r', "").replace('\n', " "));

    let (total, used, pct) = mem_status();
    println!("内存      : 已用 {} / 共 {} ({}%)", human(used), human(total), pct);

    let up_ms = unsafe { GetTickCount64() };
    println!("运行时间  : {}", human_secs(up_ms / 1000));

    let mask = unsafe { GetLogicalDrives() };
    for i in 0..26u32 {
        if mask & (1 << i) == 0 {
            continue;
        }
        let letter = (b'A' + i as u8) as char;
        if let Some((total, used, free)) = disk_info(letter) {
            println!(
                "磁盘 {}:  已用 {} / 共 {} ({:.0}%)  剩余 {}",
                letter,
                human(used),
                human(total),
                used as f64 * 100.0 / total as f64,
                human(free)
            );
        }
    }
    0
}

// ---------------------------------------------------------------- scan (剪枝)
fn cmd_scan(args: &[String]) -> i32 {
    let mut root = "C:\\".to_string();
    let mut min_mb: f64 = 100.0;
    let mut limit: usize = 50;
    let mut use_cache = true;

    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--min-mb" => {
                if let Some(v) = args.get(i + 1) {
                    min_mb = v.parse().unwrap_or(100.0);
                }
                i += 2;
            }
            "--limit" => {
                if let Some(v) = args.get(i + 1) {
                    limit = v.parse().unwrap_or(50);
                }
                i += 2;
            }
            "--no-cache" => {
                use_cache = false;
                i += 1;
            }
            a if !a.starts_with("--") => {
                root = a.to_string();
                i += 1;
            }
            _ => i += 1,
        }
    }

    let min_bytes = (min_mb * 1024.0 * 1024.0) as u64;
    println!("扫描 {} 中（阈值 {} MB，剪枝缓存 {}）…", root, min_mb, if use_cache { "开" } else { "关" });
    let r = scan::find_large_files(&root, min_bytes, limit, use_cache);
    for (size, path) in &r.files {
        println!("{:>10}  {}", human(*size), path);
    }
    println!(
        "找到 {} 个文件 | 扫了 {} 个目录，剪掉 {} 个目录，看了 {} 个文件 | 用时 {:.1}s",
        r.files.len(),
        r.scanned_dirs,
        r.pruned_dirs,
        r.scanned_files,
        r.elapsed
    );
    0
}

// ---------------------------------------------------------------- lan
fn cmd_lan(args: &[String]) -> i32 {
    // 用 PowerShell 取本机活动网卡的 IPv4/掩码 → 算 /24 网段
    let cidr = if let Some(a) = args.first() {
        a.clone()
    } else {
        let (_, out, _) = proc::run(
            proc::Shell::PowerShell,
            "(Get-NetIPConfiguration | Where-Object {$_.IPv4DefaultGateway} | Select-Object -First 1).IPv4Address.IPAddress",
            20,
        );
        let ip = out.trim().lines().next().unwrap_or("").trim().to_string();
        if ip.is_empty() {
            eprintln!("取不到本机 IP，请手工指定网段：opsbox-rs lan 192.168.1.0/24");
            return 1;
        }
        let mut parts: Vec<&str> = ip.split('.').collect();
        if parts.len() == 4 {
            parts[3] = "0";
            format!("{}/24", parts.join("."))
        } else {
            eprintln!("解析 IP 失败: {}", ip);
            return 1;
        }
    };

    let base = cidr.split('/').next().unwrap_or("").to_string();
    let mut oct: Vec<u8> = base.split('.').filter_map(|x| x.parse().ok()).collect();
    if oct.len() != 4 {
        eprintln!("网段格式不对: {}", cidr);
        return 1;
    }
    oct[3] = 0;
    println!("扫描 {} …（ping 存活 → ARP）", cidr);

    let mut alive = Vec::new();
    for i in 1..=254u8 {
        oct[3] = i;
        let ip = format!("{}.{}.{}.{}", oct[0], oct[1], oct[2], oct[3]);
        alive.push(ip);
    }
    // 用 8 个线程并发 ping
    let results = std::sync::Arc::new(std::sync::Mutex::new(Vec::<String>::new()));
    let idx = std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
    let mut hs = Vec::new();
    for _ in 0..16 {
        let alive = alive.clone();
        let results = results.clone();
        let idx = idx.clone();
        hs.push(std::thread::spawn(move || loop {
            let i = idx.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            if i >= alive.len() {
                return;
            }
            let ip = &alive[i];
            let args = vec!["-n".into(), "1".into(), "-w".into(), "400".into(), ip.clone()];
            let (code, _, _) = proc::run_program("ping.exe", &args, 5);
            if code == 0 {
                results.lock().unwrap().push(ip.clone());
            }
        }));
    }
    for h in hs {
        let _ = h.join();
    }
    let mut found = results.lock().unwrap().clone();
    found.sort();
    for ip in &found {
        println!("  {}", ip);
    }
    println!("存活 {} 台", found.len());
    0
}

// ---------------------------------------------------------------- ai（走 curl.exe，https 由系统 curl 处理）
fn cmd_ai(args: &[String]) -> i32 {
    let text = args.join(" ");
    if text.trim().is_empty() {
        println!("用法: opsbox-rs ai <问题>");
        return 1;
    }
    let base = env::var("OPSBOX_AI_BASE").unwrap_or_default();
    let model = env::var("OPSBOX_AI_MODEL").unwrap_or_default();
    let key = env::var("OPSBOX_AI_KEY").unwrap_or_default();
    if base.trim().is_empty() || model.trim().is_empty() || key.trim().is_empty() {
        println!("需要环境变量 OPSBOX_AI_BASE / OPSBOX_AI_MODEL / OPSBOX_AI_KEY（OpenAI 兼容接口）");
        return 1;
    }

    let body = format!(
        "{{\"model\":\"{}\",\"messages\":[{{\"role\":\"user\",\"content\":\"{}\"}}],\"stream\":false}}",
        model,
        text.replace('\\', "\\\\").replace('"', "\\\"")
    );
    let args = vec![
        "-s".into(),
        "-X".into(),
        "POST".into(),
        format!("{}/chat/completions", base.trim_end_matches('/')),
        "-H".into(),
        "Content-Type: application/json".into(),
        "-H".into(),
        format!("Authorization: Bearer {}", key),
        "-d".into(),
        body,
    ];
    let (code, out, _) = proc::run_program("curl.exe", &args, 120);
    println!("{}", out.trim());
    if code != 0 { 1 } else { 0 }
}

// ---------------------------------------------------------------- clean-size
fn cmd_clean_size(args: &[String]) -> i32 {
    let root = args.first().cloned().unwrap_or_else(|| "C:\\".into());
    println!("统计 {} 下一级目录大小…", root);
    let mut items: Vec<(u64, String)> = Vec::new();
    if let Ok(rd) = std::fs::read_dir(&root) {
        for e in rd.flatten() {
            let p = e.path();
            if e.metadata().map(|m| m.is_dir()).unwrap_or(false) {
                let sz = dir_size(&p);
                items.push((sz, p.to_string_lossy().to_string()));
            }
        }
    }
    items.sort_by(|a, b| b.0.cmp(&a.0));
    let total: u64 = items.iter().map(|x| x.0).sum();
    for (s, p) in items.iter().take(20) {
        println!("{:>10}  {:>5.1}%  {}", human(*s), *s as f64 * 100.0 / (total.max(1) as f64), p);
    }
    println!("合计 {}", human(total));
    0
}

fn dir_size(p: &std::path::Path) -> u64 {
    let mut total = 0u64;
    let mut stack = vec![p.to_path_buf()];
    while let Some(d) = stack.pop() {
        if let Ok(rd) = std::fs::read_dir(&d) {
            for e in rd.flatten() {
                if let Ok(m) = e.metadata() {
                    if m.is_dir() {
                        stack.push(e.path());
                    } else {
                        total += m.len();
                    }
                }
            }
        }
    }
    total
}

// ---------------------------------------------------------------- main
fn usage() {
    println!("opsbox-rs 2.2.0 —— 运维工具箱 Rust 版（零依赖 / 静默窗口）");
    println!();
    println!("用法: opsbox-rs <命令> [参数]");
    println!("  exec cmd \"命令\"        用 cmd.exe 执行（静默，无黑框）");
    println!("  exec ps  \"脚本\"        用 PowerShell 执行（静默）");
    println!("  sysinfo                系统信息（CPU/内存/磁盘/运行时间）");
    println!("  scan <目录>             剪枝版大文件扫描  [--min-mb 100] [--limit 50] [--no-cache]");
    println!("  lan [CIDR]             同网段存活设备扫描");
    println!("  clean-size <目录>      一级目录大小排行");
    println!("  ai <问题>              OpenAI 兼容 /chat/completions（环境变量 OPSBOX_AI_BASE / MODEL / KEY）");
    println!("  help                   显示帮助");
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() {
        usage();
        return;
    }
    let code = match args[0].as_str() {
        "exec" => {
            let rest = &args[1..];
            match rest.first().map(|s| s.as_str()) {
                Some("cmd") => {
                    let script = rest[1..].join(" ");
                    if script.trim().is_empty() {
                        eprintln!("用法: opsbox-rs exec cmd \"命令\"");
                        2
                    } else {
                        let (c, out, t) = proc::run(proc::Shell::Cmd, &script, 0);
                        print!("{}", out);
                        eprintln!("[exit={} 用时 {:.2}s]", c, t);
                        c
                    }
                }
                Some("ps") => {
                    let script = rest[1..].join(" ");
                    let (c, out, t) = proc::run(proc::Shell::PowerShell, &script, 0);
                    print!("{}", out);
                    eprintln!("[exit={} 用时 {:.2}s]", c, t);
                    c
                }
                _ => {
                    eprintln!("用法: opsbox-rs exec cmd|ps \"...\"");
                    2
                }
            }
        }
        "sysinfo" => cmd_sysinfo(),
        "scan" => cmd_scan(&args[1..]),
        "lan" => cmd_lan(&args[1..]),
        "clean-size" => cmd_clean_size(&args[1..]),
        "ai" => cmd_ai(&args[1..]),
        "help" | "-h" | "--help" => {
            usage();
            0
        }
        other => {
            eprintln!("未知命令: {}", other);
            usage();
            2
        }
    };
    std::process::exit(code);
}
