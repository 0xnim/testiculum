/// testiculum — Generic Test Execution Interface (Rust trait definitions).
///
/// **NOTE:** This file is a stub/spec. To compile it, copy into a crate with:
///   edition = "2021"  (or 2018+)
///   [dependencies]
///   async-trait = "0.1"
///   tokio = { version = "1", features = ["process"] }
///
/// The async trait pattern uses the `#[async_trait]` macro from the
/// `async-trait` crate, which transforms `async fn` in traits into
/// `Pin<Box<dyn Future>>` return types — needed until native async traits
/// stabilize in Rust.
///
/// # Quick Start
///
/// ```rust,ignore
/// use testiculum_interface::*;
///
/// let mut registry = AdapterRegistry::new();
/// registry.register(Box::new(PytestAdapter::new()));
///
/// let adapter = registry.select(&project_root).unwrap();
/// let result = adapter.run(&config).await;
/// println!("{}/{} passed", result.passed, result.total);
/// ```

use std::collections::HashMap;
use std::path::PathBuf;

// ─────────────────────────────────────────────────────────
// Data Structures (primitives only — no language-specific fields)
// ─────────────────────────────────────────────────────────

/// Configuration for a single test run.
#[derive(Debug, Clone)]
pub struct TestConfig {
    /// Shell command that invokes the test runner (e.g. ``"pytest"``, ``"npx jest"``).
    pub command: String,
    /// Working directory for the test run.
    /// Uses current directory if `None`.
    pub workdir: Option<PathBuf>,
    /// Environment variables merged over inherited env before the run.
    pub environment: HashMap<String, String>,
    /// Runtime binary paths by logical name (e.g. ``"python3"``, ``"node"``).
    pub runtime_paths: HashMap<String, String>,
    /// Hard wall-clock timeout in seconds. `None` = no timeout.
    pub timeout_seconds: Option<u64>,
    /// Project root. Defaults to `workdir`. Used for adapter detection.
    pub project_root: Option<PathBuf>,
    /// Additional arguments appended to the test runner command.
    pub extra_args: Vec<String>,
}

impl Default for TestConfig {
    fn default() -> Self {
        Self {
            command: String::new(),
            workdir: None,
            environment: HashMap::new(),
            runtime_paths: HashMap::new(),
            timeout_seconds: None,
            project_root: None,
            extra_args: Vec::new(),
        }
    }
}

/// A single test failure with optional structured metadata.
#[derive(Debug, Clone)]
pub struct TestFailure {
    /// Test name / nodeid / fullName / fully-qualified-name.
    pub name: String,
    /// Test suite, class, or file name.
    pub suite: Option<String>,
    /// Short failure message or assertion error.
    pub message: Option<String>,
    /// Full traceback or failure detail.
    pub traceback: Option<String>,
    /// Source file path (relative to project_root).
    pub file: Option<String>,
    /// Source line number.
    pub line: Option<u32>,
}

/// Structured result of a single test run.
///
/// Language-agnostic — populated by adapters from each framework's output format.
#[derive(Debug, Clone)]
pub struct TestResult {
    pub passed: u32,
    pub failed: u32,
    pub skipped: u32,
    pub errors: u32,
    pub total: u32,
    pub exit_code: i32,
    pub duration_ms: u64,
    pub stdout_log: String,
    pub stderr_log: String,
    pub failures: Vec<TestFailure>,
    pub timed_out: bool,
    pub error_message: Option<String>,
}

impl TestResult {
    /// True if the run completed without failures or process-level errors.
    pub fn success(&self) -> bool {
        self.exit_code == 0 && self.failed == 0 && self.errors == 0
    }
}

/// Static metadata about an adapter, used for discovery and reporting.
#[derive(Debug, Clone)]
pub struct AdapterInfo {
    /// Unique adapter identifier (e.g. ``"python-pytest"``).
    pub name: String,
    /// Supported language tags (e.g. ``["python"]``, ``["javascript", "typescript"]``).
    pub languages: Vec<String>,
    /// Adapter version (semver).
    pub version: String,
    /// Human-readable description of what a project needs for this adapter.
    pub project_requirements: Vec<String>,
}

// ─────────────────────────────────────────────────────────
// Core Trait (one required method — the entire contract)
// ─────────────────────────────────────────────────────────

/// The abstract test adapter interface.
///
/// Every language-specific adapter implements this trait. The daemon core
/// never accesses language-specific functionality directly — it only calls
/// `info()`, `can_handle()`, and `run()`.
///
/// Adapters are stateless: `run()` MUST be safe to call concurrently on
/// the same instance. Implement `Send + Sync` accordingly.
#[async_trait::async_trait]
pub trait TestAdapter: Send + Sync {
    /// Return static metadata about this adapter.
    fn info(&self) -> AdapterInfo;

    /// Detect whether this adapter applies to the given project.
    ///
    /// This is how `AdapterRegistry` selects the right adapter: it calls
    /// `can_handle` on each registered adapter until one returns `true`.
    fn can_handle(&self, project_root: &std::path::Path) -> bool;

    /// Execute tests according to `config` and return structured results.
    ///
    /// # Contract
    ///
    /// Implementations MUST:
    /// 1. Resolve runner paths from `config.runtime_paths` (if provided).
    /// 2. Append `config.extra_args` to the test command.
    /// 3. Respect `config.timeout_seconds`.
    /// 4. Catch all panics/errors — return a `TestResult` with `error_message`.
    async fn run(&self, config: &TestConfig) -> TestResult;
}

// ─────────────────────────────────────────────────────────
// Adapter Registry
// ─────────────────────────────────────────────────────────

/// Discovers and selects `TestAdapter` implementations at runtime.
pub struct AdapterRegistry {
    adapters: Vec<Box<dyn TestAdapter>>,
}

impl AdapterRegistry {
    pub fn new() -> Self {
        Self {
            adapters: Vec::new(),
        }
    }

    /// Register a new adapter (first match wins).
    pub fn register(&mut self, adapter: Box<dyn TestAdapter>) {
        self.adapters.push(adapter);
    }

    /// Load adapters from a dynamic library (.so / .dylib / .dll).
    ///
    /// The library is expected to export a function:
    /// ```ignore
    /// #[no_mangle]
    /// pub extern "C" fn register_adapters(registry: &mut AdapterRegistry) { ... }
    /// ```
    pub fn register_library(&mut self, _lib_path: &std::path::Path) -> Result<(), Box<dyn std::error::Error>> {
        // TODO: implement dynamic loading via libloading crate
        // let lib = unsafe { libloading::Library::new(lib_path) }?;
        // unsafe {
        //     let func: libloading::Symbol<fn(&mut AdapterRegistry)> = lib.get(b"register_adapters")?;
        //     func(self);
        // }
        Ok(())
    }

    /// Return the first adapter whose `can_handle` returns `true`.
    ///
    /// Returns `None` if no adapter matches.
    pub fn select(&self, project_root: &std::path::Path) -> Option<&dyn TestAdapter> {
        for adapter in &self.adapters {
            if adapter.can_handle(project_root) {
                return Some(adapter.as_ref());
            }
        }
        None
    }

    /// List metadata for all registered adapters.
    pub fn list_available(&self) -> Vec<AdapterInfo> {
        self.adapters.iter().map(|a| a.info()).collect()
    }
}

// ─────────────────────────────────────────────────────────
// Example: PytestAdapter (outline / reference implementation)
// ─────────────────────────────────────────────────────────

/// Adapter for Python projects using pytest.
pub struct PytestAdapter;

#[async_trait::async_trait]
impl TestAdapter for PytestAdapter {
    fn info(&self) -> AdapterInfo {
        AdapterInfo {
            name: "python-pytest".into(),
            languages: vec!["python".into()],
            version: "1.0.0".into(),
            project_requirements: vec![
                "pytest.ini or [tool.pytest] in pyproject.toml".into(),
            ],
        }
    }

    fn can_handle(&self, project_root: &std::path::Path) -> bool {
        let indicators = ["pytest.ini", "setup.cfg", "tox.ini"];
        if indicators.iter().any(|f| project_root.join(f).exists()) {
            return true;
        }
        // Check pyproject.toml for [tool.pytest]
        let pyproject = project_root.join("pyproject.toml");
        if pyproject.exists() {
            if let Ok(content) = std::fs::read_to_string(&pyproject) {
                if content.contains("[tool.pytest") {
                    return true;
                }
            }
        }
        false
    }

    async fn run(&self, config: &TestConfig) -> TestResult {
        let python = config
            .runtime_paths
            .get("python3")
            .cloned()
            .unwrap_or_else(|| "python3".to_string());

        let mut cmd = tokio::process::Command::new(&python);
        cmd.arg("-m").arg("pytest").arg("--tb=short");

        if !config.extra_args.is_empty() {
            cmd.args(&config.extra_args);
        }

        if let Some(ref workdir) = config.workdir {
            cmd.current_dir(workdir);
        } else if let Some(ref root) = config.project_root {
            cmd.current_dir(root);
        }

        // Merge environment
        cmd.envs(&config.environment);

        let start = std::time::Instant::now();

        let output = if let Some(timeout) = config.timeout_seconds {
            tokio::time::timeout(
                std::time::Duration::from_secs(timeout),
                cmd.output(),
            )
            .await
        } else {
            Ok(cmd.output().await.unwrap_or_else(|e| {
                return tokio::process::Output {
                    status: std::process::ExitStatus::from_raw(-1),
                    stdout: Vec::new(),
                    stderr: e.to_string().into_bytes(),
                };
            }))
        };

        let duration_ms = start.elapsed().as_millis() as u64;

        match output {
            Err(_elapsed) => TestResult {
                timed_out: true,
                error_message: Some(format!(
                    "Test run timed out after {}s",
                    config.timeout_seconds.unwrap_or(0)
                )),
                duration_ms,
                ..Default::default()
            },
            Ok(output) => TestResult {
                exit_code: output.status.code().unwrap_or(-1),
                duration_ms,
                stdout_log: String::from_utf8_lossy(&output.stdout).to_string(),
                stderr_log: String::from_utf8_lossy(&output.stderr).to_string(),
                ..Default::default()
            },
        }
    }
}

// ─────────────────────────────────────────────────────────
// Tests
// ─────────────────────────────────────────────────────────

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    #[test]
    fn test_config_default() {
        let cfg = TestConfig::default();
        assert!(cfg.command.is_empty());
        assert!(cfg.workdir.is_none());
        assert!(cfg.environment.is_empty());
    }

    #[test]
    fn test_result_success() {
        let r = TestResult {
            passed: 10,
            total: 10,
            exit_code: 0,
            ..Default::default()
        };
        assert!(r.success());
    }

    #[test]
    fn test_result_failure() {
        let r = TestResult {
            failed: 1,
            exit_code: 1,
            ..Default::default()
        };
        assert!(!r.success());
    }

    #[test]
    fn test_registry_empty() {
        let registry = AdapterRegistry::new();
        assert!(registry.select(Path::new("/nonexistent")).is_none());
        assert!(registry.list_available().is_empty());
    }

    #[test]
    fn test_registry_select() {
        let mut registry = AdapterRegistry::new();
        registry.register(Box::new(PytestAdapter));
        assert_eq!(registry.list_available().len(), 1);
        assert_eq!(registry.list_available()[0].name, "python-pytest");
    }

    #[test]
    fn test_pytest_adapter_info() {
        let adapter = PytestAdapter;
        let info = adapter.info();
        assert_eq!(info.name, "python-pytest");
        assert!(info.languages.contains(&"python".to_string()));
    }
}
