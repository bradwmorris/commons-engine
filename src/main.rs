use axum::{
    Router,
    body::{Body, to_bytes},
    extract::{Request, State},
    http::{HeaderMap, HeaderValue, Method, StatusCode},
    response::{IntoResponse, Response},
};
use serde_json::Value;
use sqlx::{
    PgPool,
    postgres::{PgConnectOptions, PgPoolOptions},
};
use std::{collections::HashMap, env, error::Error, sync::Arc, time::Duration};
use tokio::{net::TcpListener, sync::Semaphore, time::timeout};

const MAX_REQUESTS: usize = 12;
const MAX_CONNECTIONS: u32 = 6;

const SNAPSHOT: &str = "SELECT json_build_object('viewer',$1::text,'projects',string_to_array($2::text,','),'traces',
            coalesce((SELECT json_agg(to_jsonb(t)-'workspace' ORDER BY synced_at DESC) FROM traces t WHERE workspace=$1),'[]'),
            'spans',coalesce((SELECT json_agg(to_jsonb(s)-'workspace' ORDER BY trace_id,turn) FROM spans s WHERE workspace=$1),'[]'))::text";

struct App {
    pool: PgPool,
    keys: Keys,
    team: String,
    projects: String,
    permits: Semaphore,
}

fn valid(v: &Value) -> bool {
    matches!(v["agent"].as_str(), Some("codex" | "pi" | "claude"))
        && v["run_id"]
            .as_str()
            .is_some_and(|s| !s.trim().is_empty() && s.len() <= 512)
        && (v["project"].is_null() || v["project"].as_str().is_some_and(|s| s.len() <= 512))
        && (v["model"].is_null() || v["model"].is_string())
        && (v["total_tokens"].is_null()
            || v["total_tokens"]
                .as_u64()
                .is_some_and(|n| n <= 9_007_199_254_740_991))
        && v["spans"].as_array().is_some_and(|rows| {
            !rows.is_empty()
                && rows.iter().all(|r| {
                    matches!(
                        r["role"].as_str(),
                        Some("user" | "assistant" | "tool_call" | "tool_result")
                    ) && ["content", "timestamp", "tool", "call_id", "instance"]
                        .iter()
                        .all(|&k| r[k].is_null() || r[k].is_string())
                        && (r["agent"].is_null()
                            || matches!(r["agent"].as_str(), Some("pi" | "codex" | "claude")))
                        && (r["role"] != "user"
                            || (r["agent"].is_null() && r["instance"].is_null()))
                        && (r["own_input"].is_null()
                            || (r["role"] == "user" && r["own_input"].is_boolean()))
                        && (r["running"].is_null()
                            || (r["role"] == "tool_call" && r["running"].is_boolean()))
                        && (r["error"].is_null() || r["error"].is_boolean())
                        && r.as_object().unwrap().keys().all(|k| {
                            matches!(
                                k.as_str(),
                                "role"
                                    | "content"
                                    | "timestamp"
                                    | "tool"
                                    | "call_id"
                                    | "error"
                                    | "agent"
                                    | "instance"
                                    | "own_input"
                                    | "running"
                            )
                        })
                })
        })
}
type Keys = HashMap<String, (String, String)>;

async fn document(body: Body, limit: usize) -> Result<Value, u16> {
    let bytes = timeout(Duration::from_secs(30), to_bytes(body, limit))
        .await
        .map_err(|_| 408u16)?
        .map_err(|err| {
            if err
                .source()
                .is_some_and(|e| e.is::<http_body_util::LengthLimitError>())
            {
                413u16
            } else {
                400u16
            }
        })?;
    serde_json::from_slice(&bytes).map_err(|_| 400u16)
}

fn header<'a>(headers: &'a HeaderMap, name: &str) -> Option<&'a str> {
    headers.get(name)?.to_str().ok()
}

fn written(result: Result<String, sqlx::Error>) -> Result<String, u16> {
    let data = result.map_err(|_| 503u16)?;
    if matches!(
        data.as_str(),
        r#"{"conflict": true}"# | r#"{"conflict":true}"#
    ) {
        return Err(409);
    }
    Ok(data)
}

async fn api(req: Request, app: &App) -> Result<String, u16> {
    let team = &app.team;
    let (parts, body) = req.into_parts();
    let headers = &parts.headers;
    match (parts.method, parts.uri.to_string().as_str()) {
        (Method::POST, "/sync") => {
            let token = header(headers, "authorization").ok_or(401u16)?;
            let (workspace, user) = app.keys.get(token).ok_or(401u16)?;
            let doc = document(body, 8_388_608).await?;
            let raw = doc.to_string();
            if !valid(&doc) || raw.contains("\\u0000") {
                return Err(400);
            }
            written(
                sqlx::query_scalar("SELECT sync_run($1,$2,$3::text::jsonb)::text")
                    .bind(workspace)
                    .bind(user)
                    .bind(raw)
                    .fetch_one(&app.pool)
                    .await,
            )
        }
        (Method::GET, "/schema") => sqlx::query_scalar(include_str!("catalog.sql"))
            .fetch_one(&app.pool)
            .await
            .map_err(|_| 503),
        (Method::POST, "/review") => {
            let origin = format!("http://{}", header(headers, "host").unwrap_or(""));
            if header(headers, "origin") != Some(origin.as_str())
                || header(headers, "x-covey-edit") != Some("1")
            {
                return Err(403);
            }
            let doc = document(body, 262144).await?;
            let id = doc["trace_id"].as_str().ok_or(400u16)?;
            let good = doc.as_object().is_some_and(|o| {
                o.len() == 3
                    && o.keys().all(|k| match k.as_str() {
                        "trace_id" => {
                            id.len() == 36
                                && id.bytes().enumerate().all(|(i, b)| {
                                    if matches!(i, 8 | 13 | 18 | 23) {
                                        b == b'-'
                                    } else {
                                        b.is_ascii_hexdigit()
                                    }
                                })
                        }
                        "revision" => doc[k].as_u64().is_some_and(|n| n < i32::MAX as u64),
                        "project" => doc[k].as_str().is_some_and(|name| {
                            name == "Unassigned" || app.projects.split(',').any(|p| p == name)
                        }),
                        "stage" => matches!(doc[k].as_str(), Some("inbox" | "reviewed")),
                        "pinned" => doc[k].is_boolean(),
                        "notes" => doc[k].is_string(),
                        _ => false,
                    })
            });
            if !good || doc.get("revision").is_none() || doc.to_string().contains("\\u0000") {
                return Err(400);
            }

            written(
                sqlx::query_scalar("SELECT review_trace($1,$2::text::jsonb)::text")
                    .bind(team)
                    .bind(doc.to_string())
                    .fetch_one(&app.pool)
                    .await,
            )
        }
        (Method::GET, "/avatars") => {
            let file = tokio::fs::read("avatars/photos.json")
                .await
                .unwrap_or_default();
            let photos: Value = serde_json::from_slice(&file).unwrap_or_default();
            Ok(photos[team.as_str()].to_string())
        }
        (Method::GET, "/snapshot") => sqlx::query_scalar(SNAPSHOT)
            .bind(team)
            .bind(&app.projects)
            .fetch_one(&app.pool)
            .await
            .map_err(|_| 503),
        _ => Err(404),
    }
}

async fn handle(State(app): State<Arc<App>>, req: Request) -> Response {
    let local = header(req.headers(), "host")
        .and_then(|h| h.split(':').next())
        .is_some_and(|h| h == "127.0.0.1" || h.eq_ignore_ascii_case("localhost"));
    let foreign = req
        .headers()
        .get_all("sec-fetch-site")
        .iter()
        .any(|v| !matches!(v.to_str(), Ok("same-origin" | "none")));
    let permit = app.permits.try_acquire();
    let (code, mime, body) = if !local || foreign {
        (403, "text/plain", Body::from("Local access only"))
    } else if permit.is_err() {
        (503, "application/json", Body::from(r#"{"error":503}"#))
    } else {
        match (req.method(), req.uri().to_string().as_str()) {
            (&Method::GET, "/covey.css") => {
                (200, "text/css", Body::from(include_str!("covey.css")))
            }
            (&Method::GET, "/covey.js") => (
                200,
                "text/javascript; charset=utf-8",
                Body::from(include_str!("covey.js")),
            ),
            (&Method::GET, "/") => (
                200,
                "text/html; charset=utf-8",
                Body::from(include_str!("index.html")),
            ),
            _ => match api(req, &app).await {
                Ok(data) => (200, "application/json", Body::from(data)),
                Err(n) => (
                    n,
                    "application/json",
                    Body::from(format!(r#"{{"error":{n}}}"#)),
                ),
            },
        }
    };
    let mut res = (StatusCode::from_u16(code).unwrap(), body).into_response();
    for (k, v) in [
        ("Content-Type", mime),
        ("Cache-Control", "no-store"),
        ("Cross-Origin-Resource-Policy", "same-origin"),
        ("X-Content-Type-Options", "nosniff"),
        (
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; img-src data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        ),
    ] {
        res.headers_mut().insert(
            axum::http::HeaderName::from_bytes(k.as_bytes()).unwrap(),
            HeaderValue::from_static(v),
        );
    }
    res
}

#[tokio::main]
async fn main() {
    if env::args().nth(1).as_deref() == Some("--ready") {
        tokio::net::TcpStream::connect("127.0.0.1:8080")
            .await
            .expect("API unavailable");
        return;
    }
    let projects = env::var("CFQ_PROJECTS").unwrap_or_else(|_| "Storefront,Platform".into());
    let mut seen = std::collections::HashSet::new();
    for name in projects.split(',') {
        assert!(
            !name.is_empty()
                && name.len() <= 48
                && name != "Unassigned"
                && name.trim() == name
                && name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b" _-".contains(&b))
                && seen.insert(name),
            "Invalid or duplicate project"
        );
    }
    let mut keys = Keys::new();
    for row in env::var("COVEY_KEYS").expect("Set COVEY_KEYS").split(',') {
        let parts: Vec<_> = row.split(':').collect();
        assert!(
            parts.len() == 4
                && !matches!(parts[1], "alice" | "bob")
                && parts[3].len() >= 32
                && parts[2] == "write"
                && parts.iter().all(|p| !p.trim().is_empty()),
            "Invalid key configuration"
        );
        assert!(
            keys.insert(
                format!("Bearer {}", parts[3]),
                (parts[0].into(), parts[1].into())
            )
            .is_none()
        );
    }
    let team =
        env::var("COVEY_LOCAL_WORKSPACE").expect("Set COVEY_LOCAL_WORKSPACE for the local viewer");
    assert!(
        keys.values().any(|(workspace, _)| workspace == &team),
        "Unknown local workspace"
    );

    let options = PgConnectOptions::new()
        .application_name("covey-api")
        .options([("statement_timeout", "15000")]);
    let pool = PgPoolOptions::new()
        .max_connections(MAX_CONNECTIONS)
        .acquire_timeout(Duration::from_secs(5))
        .connect_with(options)
        .await
        .expect("Cannot connect to Postgres");
    sqlx::raw_sql(include_str!("schema.sql"))
        .execute(&pool)
        .await
        .expect("Cannot initialize Postgres");
    if env::var("CFQ_EXAMPLES").as_deref() == Ok("1") {
        sqlx::raw_sql(include_str!("examples.sql"))
            .execute(&pool)
            .await
            .expect("Cannot load examples");
    }
    let app = Arc::new(App {
        projects,
        pool,
        keys,
        team,
        permits: Semaphore::new(MAX_REQUESTS),
    });
    let router = Router::new().fallback(handle).with_state(app);
    let listener = TcpListener::bind(env::var("BIND").unwrap_or("127.0.0.1:8787".into()))
        .await
        .unwrap();
    axum::serve(listener, router).await.unwrap();
}
