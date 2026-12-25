//! 静默执行外部命令：Windows 下永远带 CREATE_NO_WINDOW，不弹黑框。

use std::io::Read;
use std::os::windows::process::CommandExt;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Copy, PartialEq)]
pub enum Shell {
    Cmd,
    PowerShell,
}

/// 简单 base64（PowerShell 的 -EncodedCommand 要 UTF-16LE 的 base64）
fn b64(data: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity((data.len() + 2) / 3 * 4);
    for chunk in data.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = ((b[0] as u32) << 16) | ((b[1] as u32) << 8) | b[2] as u32;
        out.push(T[(n >> 18 & 63) as usize] as char);
        out.push(T[(n >> 12 & 63) as usize] as char);
        out.push(if chunk.len() > 1 { T[(n >> 6 & 63) as usize] as char } else { '=' });
        out.push(if chunk.len() > 2 { T[(n & 63) as usize] as char } else { '=' });
    }
    out
}

fn ps_encoded(script: &str) -> String {
    let prelude = "$ErrorActionPreference='Continue';$ProgressPreference='SilentlyContinue';\
try{[Console]::OutputEncoding=[System.Text.Encoding]::UTF8}catch{};$OutputEncoding=[System.Text.Encoding]::UTF8;";
    let full = format!("{}{}", prelude, script);
    let mut utf16 = Vec::with_capacity(full.len() * 2);
    for u in full.encode_utf16() {
        utf16.extend_from_slice(&u.to_le_bytes());
    }
    b64(&utf16)
}

#[link(name = "kernel32")]
extern "system" {
    fn MultiByteToWideChar(code_page: u32, flags: u32, mb: *const u8, cb: i32, wc: *mut u16, cch: i32) -> i32;
}

/// 把子进程输出转成 String：先按 UTF-8 严格解码，不是合法 UTF-8 就按 GBK(936) 解码
fn to_string(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        return String::new();
    }
    unsafe {
        let mut cp: u32 = 65001;
        let mut flags: u32 = 8; // MB_ERR_INVALID_CHARS
        let mut n = MultiByteToWideChar(cp, flags, bytes.as_ptr(), bytes.len() as i32, std::ptr::null_mut(), 0);
        if n == 0 {
            cp = 936; // GBK
            flags = 0;
            n = MultiByteToWideChar(cp, flags, bytes.as_ptr(), bytes.len() as i32, std::ptr::null_mut(), 0);
        }
        if n <= 0 {
            return String::from_utf8_lossy(bytes).to_string();
        }
        let mut buf: Vec<u16> = vec![0u16; n as usize];
        MultiByteToWideChar(cp, flags, bytes.as_ptr(), bytes.len() as i32, buf.as_mut_ptr(), n);
        String::from_utf16_lossy(&buf)
    }
}

/// 执行并捕获输出。返回 (退出码, 输出, 耗时秒)
pub fn run(kind: Shell, script: &str, timeout_secs: u64) -> (i32, String, f64) {
    let start = Instant::now();
    let mut cmd = match kind {
        Shell::Cmd => {
            let mut c = Command::new("cmd.exe");
            c.args(["/d", "/s", "/c", script]);
            c
        }
        Shell::PowerShell => {
            let mut c = Command::new("powershell.exe");
            c.args([
                "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-EncodedCommand", &ps_encoded(script),
            ]);
            c
        }
    };
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(CREATE_NO_WINDOW);          // ← 静默窗口：不弹黑框

    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => return (127, format!("无法启动进程: {}", e), 0.0),
    };

    // 轮询等待（支持超时）
    let mut timed_out = false;
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) => {
                if timeout_secs > 0 && start.elapsed() >= Duration::from_secs(timeout_secs) {
                    timed_out = true;
                    let _ = child.kill();
                    break;
                }
                std::thread::sleep(Duration::from_millis(20));
            }
            Err(_) => break,
        }
    }

    let mut buf = Vec::new();
    if let Some(mut out) = child.stdout.take() {
        let _ = out.read_to_end(&mut buf);
    }
    if let Some(mut err) = child.stderr.take() {
        let mut eb = Vec::new();
        let _ = err.read_to_end(&mut eb);
        if !eb.is_empty() {
            buf.extend_from_slice(&eb);
        }
    }
    let code = child.wait().ok().and_then(|s| s.code()).unwrap_or(-1);
    let mut text = to_string(&buf);
    if timed_out {
        text.push_str(&format!("\n[TIMEOUT] 超过 {}s，已终止\n", timeout_secs));
    }
    let code = if timed_out { 124 } else { code };
    (code, text, start.elapsed().as_secs_f64())
}

/// 直接跑一个程序（不带 shell），同样静默
pub fn run_program(program: &str, args: &[String], timeout_secs: u64) -> (i32, String, f64) {
    let start = Instant::now();
    let mut cmd = Command::new(program);
    cmd.args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(CREATE_NO_WINDOW);
    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => return (127, format!("无法启动 {}: {}", program, e), 0.0),
    };
    let mut timed_out = false;
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) => {
                if timeout_secs > 0 && start.elapsed() >= Duration::from_secs(timeout_secs) {
                    timed_out = true;
                    let _ = child.kill();
                    break;
                }
                std::thread::sleep(Duration::from_millis(20));
            }
            Err(_) => break,
        }
    }
    let mut buf = Vec::new();
    if let Some(mut out) = child.stdout.take() {
        let _ = out.read_to_end(&mut buf);
    }
    if let Some(mut err) = child.stderr.take() {
        let mut eb = Vec::new();
        let _ = err.read_to_end(&mut eb);
        buf.extend_from_slice(&eb);
    }
    let code = child.wait().ok().and_then(|s| s.code()).unwrap_or(-1);
    (if timed_out { 124 } else { code }, to_string(&buf), start.elapsed().as_secs_f64())
}
