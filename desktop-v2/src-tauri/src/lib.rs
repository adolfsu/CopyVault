use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::Mutex;

use serde_json::{Value, json};
use tauri::{Manager, State};

struct CoreProcess {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

impl CoreProcess {
    fn start(program: &Path, data_dir: &Path) -> Result<Self, String> {
        let mut command = Command::new(program);
        command
            .env("MARKET_LIBRARY_HOME", data_dir)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());

        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }

        let mut child = command
            .spawn()
            .map_err(|error| format!("无法启动 Python 本地服务：{error}"))?;
        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| "Python 本地服务没有打开输入通道".to_string())?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "Python 本地服务没有打开输出通道".to_string())?;
        let mut process = Self {
            child,
            stdin,
            stdout: BufReader::new(stdout),
        };

        let ready = process.read_response()?;
        if ready.get("ready") != Some(&Value::Bool(true)) {
            return Err("Python 本地服务未能初始化隔离文案库".into());
        }
        Ok(process)
    }

    fn request(&mut self, action: &str, payload: Value) -> Result<Value, String> {
        if let Some(status) = self.child.try_wait().map_err(|error| error.to_string())? {
            return Err(format!("Python 本地服务已退出，状态为 {status}"));
        }
        let mut request = json!({ "action": action });
        if let (Some(target), Some(source)) = (request.as_object_mut(), payload.as_object()) {
            target.extend(source.clone());
        }
        serde_json::to_writer(&mut self.stdin, &request).map_err(|error| error.to_string())?;
        self.stdin
            .write_all(b"\n")
            .and_then(|_| self.stdin.flush())
            .map_err(|error| format!("无法发送本地请求：{error}"))?;
        let response = self.read_response()?;
        if response.get("ok") == Some(&Value::Bool(true)) {
            response
                .get("result")
                .cloned()
                .ok_or_else(|| "本地服务响应缺少结果".into())
        } else {
            Err(response
                .get("error")
                .and_then(Value::as_str)
                .unwrap_or("本地服务返回错误")
                .to_string())
        }
    }

    fn read_response(&mut self) -> Result<Value, String> {
        let mut line = String::new();
        let bytes = self
            .stdout
            .read_line(&mut line)
            .map_err(|error| format!("读取本地服务响应失败：{error}"))?;
        if bytes == 0 {
            return Err("Python 本地服务在响应前关闭了输出通道".into());
        }
        serde_json::from_str(&line).map_err(|error| format!("本地服务响应格式错误：{error}"))
    }
}

impl Drop for CoreProcess {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

struct CoreState(Mutex<CoreProcess>);

fn with_core(state: State<'_, CoreState>, operation: &str, payload: Value) -> Result<Value, String> {
    let mut core = state
        .0
        .lock()
        .map_err(|_| "本地服务状态锁已失效".to_string())?;
    core.request(operation, payload)
}

#[tauri::command]
fn list_claims(state: State<'_, CoreState>) -> Result<Value, String> {
    with_core(state, "list_claims", json!({}))
}

#[tauri::command]
fn query_claims(state: State<'_, CoreState>, query: Value) -> Result<Value, String> {
    with_core(state, "query_claims", json!({ "query": query }))
}

#[tauri::command]
fn list_tags(state: State<'_, CoreState>) -> Result<Value, String> {
    with_core(state, "list_tags", json!({}))
}

#[tauri::command]
fn list_products(state: State<'_, CoreState>) -> Result<Value, String> {
    with_core(state, "list_products", json!({}))
}

#[tauri::command]
fn export_approved(state: State<'_, CoreState>) -> Result<Value, String> {
    with_core(state, "export_approved", json!({}))
}

#[tauri::command]
fn export_tag_audit(state: State<'_, CoreState>) -> Result<Value, String> {
    with_core(state, "export_tag_audit", json!({}))
}

#[tauri::command(rename_all = "camelCase")]
fn apply_tag_suggestions(state: State<'_, CoreState>, suggestions: Value) -> Result<Value, String> {
    with_core(state, "apply_tag_suggestions", json!({ "suggestions": suggestions }))
}

#[tauri::command]
fn import_batch(state: State<'_, CoreState>, batch_data: Value) -> Result<Value, String> {
    with_core(state, "import_batch", json!({ "batch_data": batch_data }))
}

#[tauri::command(rename_all = "camelCase")]
fn backup_before_update(state: State<'_, CoreState>) -> Result<Value, String> {
    with_core(state, "backup_before_update", json!({}))
}

#[tauri::command]
fn create_category(state: State<'_, CoreState>, name: String) -> Result<Value, String> {
    with_core(state, "create_category", json!({ "name": name }))
}

#[tauri::command]
fn create_product(state: State<'_, CoreState>, name: String, primary_category_id: Option<String>, category_name: Option<String>) -> Result<Value, String> {
    with_core(state, "create_product", json!({ "name": name, "primary_category_id": primary_category_id, "category_name": category_name }))
}

#[tauri::command(rename_all = "camelCase")]
fn update_product(state: State<'_, CoreState>, product_id: String, name: String, primary_category_id: Option<String>, category_name: Option<String>) -> Result<Value, String> {
    with_core(state, "update_product", json!({ "product_id": product_id, "name": name, "primary_category_id": primary_category_id, "category_name": category_name }))
}

#[tauri::command(rename_all = "camelCase")]
fn set_product_active(state: State<'_, CoreState>, product_id: String, is_active: bool) -> Result<Value, String> {
    with_core(state, "set_product_active", json!({ "product_id": product_id, "is_active": is_active }))
}

#[tauri::command(rename_all = "camelCase")]
fn delete_product(state: State<'_, CoreState>, product_id: String) -> Result<Value, String> {
    with_core(state, "delete_product", json!({ "product_id": product_id }))
}

#[tauri::command(rename_all = "camelCase")]
fn create_claim(state: State<'_, CoreState>, text: String, groups: Value, product_ids: Vec<String>, sentence_type: Option<String>) -> Result<Value, String> {
    with_core(state, "create_claim", json!({ "text": text, "groups": groups, "product_ids": product_ids, "sentence_type": sentence_type }))
}

#[tauri::command(rename_all = "camelCase")]
fn edit_claim(state: State<'_, CoreState>, claim_id: String, updated_at: String, text: String, status: String, sentence_type: Option<String>, groups: Value, product_ids: Vec<String>) -> Result<Value, String> {
    with_core(state, "edit_claim", json!({ "claim_id": claim_id, "updated_at": updated_at, "text": text, "status": status, "sentence_type": sentence_type, "groups": groups, "product_ids": product_ids }))
}

#[tauri::command(rename_all = "camelCase")]
fn delete_claim(state: State<'_, CoreState>, claim_id: String) -> Result<Value, String> {
    with_core(state, "delete_claim", json!({ "claim_id": claim_id }))
}

#[tauri::command(rename_all = "camelCase")]
fn append_links(state: State<'_, CoreState>, versions: Value, tag_ids: Vec<String>, product_ids: Vec<String>) -> Result<Value, String> {
    with_core(state, "append_links", json!({ "versions": versions, "tag_ids": tag_ids, "product_ids": product_ids }))
}

#[tauri::command]
fn set_claim_tags(state: State<'_, CoreState>, claim_id: String, groups: Value) -> Result<Value, String> {
    with_core(state, "set_claim_tags", json!({ "claim_id": claim_id, "groups": groups }))
}

#[tauri::command(rename_all = "camelCase")]
fn set_claim_products(state: State<'_, CoreState>, claim_ids: Vec<String>, product_ids: Vec<String>) -> Result<Value, String> {
    with_core(state, "set_claim_products", json!({ "claim_ids": claim_ids, "product_ids": product_ids }))
}

#[tauri::command(rename_all = "camelCase")]
fn set_claim_links(state: State<'_, CoreState>, claim_id: String, groups: Value, product_ids: Vec<String>) -> Result<Value, String> {
    with_core(state, "set_claim_links", json!({ "claim_id": claim_id, "groups": groups, "product_ids": product_ids }))
}

#[tauri::command(rename_all = "camelCase")]
fn set_review_status(state: State<'_, CoreState>, claim_id: String, updated_at: String, status: String) -> Result<Value, String> {
    with_core(state, "set_review_status", json!({ "claim_id": claim_id, "updated_at": updated_at, "status": status }))
}

#[tauri::command(rename_all = "camelCase")]
fn rename_tag(state: State<'_, CoreState>, tag_id: String, name: String) -> Result<Value, String> {
    with_core(state, "rename_tag", json!({ "tag_id": tag_id, "name": name }))
}

#[tauri::command(rename_all = "camelCase")]
fn merge_tags(state: State<'_, CoreState>, source_id: String, target_id: String) -> Result<Value, String> {
    with_core(state, "merge_tags", json!({ "source_id": source_id, "target_id": target_id }))
}

#[tauri::command(rename_all = "camelCase")]
fn delete_tag(state: State<'_, CoreState>, tag_id: String) -> Result<Value, String> {
    with_core(state, "delete_tag", json!({ "tag_id": tag_id }))
}

#[tauri::command]
fn get_agent_context(app: tauri::AppHandle) -> Result<Value, String> {
    let skill = locate_skill_file(&app)?;
    let folder = skill.parent().ok_or("Skill 文件夹路径无效")?;
    let data_dir = app.path().app_data_dir().map_err(|error| error.to_string())?;
    let server = if cfg!(windows) {
        app.path().resource_dir().map_err(|error| error.to_string())?.join("market-library-core.exe")
    } else {
        app.path().resource_dir().map_err(|error| error.to_string())?.join("market-library-core")
    };
    let mcp_config = json!({
        "mcpServers": {
            "market-library": {
                "command": server.display().to_string(),
                "args": ["--mcp"],
                "env": { "MARKET_LIBRARY_HOME": data_dir.display().to_string() },
            }
        }
    });
    Ok(json!({
        "skill_folder": folder.display().to_string(),
        "data_dir": data_dir.display().to_string(),
        "mcp_config": mcp_config,
        "mcp_server": server.display().to_string(),
    }))
}

fn locate_skill_file(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    let packaged = app.path().resource_dir()
        .map_err(|error| error.to_string())?
        .join("skills")
        .join("market-claims-import")
        .join("SKILL.md");
    if packaged.is_file() {
        return Ok(packaged);
    }
    #[cfg(debug_assertions)]
    let development = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..")
        .join("skills")
        .join("market-claims-import")
        .join("SKILL.md");
    #[cfg(debug_assertions)]
    if development.is_file() {
        return Ok(development);
    }
    Err("未找到 Skill 文件".into())
}

#[tauri::command]
fn open_skill_folder(app: tauri::AppHandle) -> Result<String, String> {
    let skill = locate_skill_file(&app)?;
    let folder = skill.parent().ok_or("Skill 文件夹路径无效")?;

    #[cfg(windows)]
    Command::new("explorer.exe")
        .arg(folder)
        .spawn()
        .map_err(|error| format!("无法打开 Skill 文件夹：{error}"))?;

    Ok(folder.display().to_string())
}

fn locate_core(app: &tauri::App) -> Result<PathBuf, String> {
    let packaged = app
        .path()
        .resource_dir()
        .map_err(|error| error.to_string())?
        .join("market-library-core.exe");
    if packaged.is_file() {
        return Ok(packaged);
    }

    #[cfg(debug_assertions)]
    let development = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("resources")
        .join("market-library-core.exe");
    #[cfg(debug_assertions)]
    if development.is_file() {
        return Ok(development);
    }
    Err("未找到 Python 本地服务程序".into())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_updater::Builder::new().build())
        .setup(|app| {
            let data_dir = app.path().app_data_dir()?;
            std::fs::create_dir_all(&data_dir)?;
            let core_path = locate_core(app).map_err(std::io::Error::other)?;
            let core = CoreProcess::start(&core_path, &data_dir)
                .map_err(std::io::Error::other)?;
            app.manage(CoreState(Mutex::new(core)));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            list_claims, query_claims, list_tags, list_products, get_agent_context, open_skill_folder,
            backup_before_update, create_category, create_product, update_product, set_product_active, delete_product, create_claim, edit_claim, delete_claim,
            append_links, set_claim_tags, set_claim_products, set_claim_links, set_review_status, rename_tag, merge_tags, delete_tag, export_approved, export_tag_audit, apply_tag_suggestions, import_batch,
        ])
        .run(tauri::generate_context!())
        .expect("无法启动文案知识库桌面端");
}
