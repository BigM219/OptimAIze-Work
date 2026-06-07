// Windows Job Object + GlobalMemoryStatusEx + NtResumeProcess via the `windows`
// crate. Equivalent to the Python winapi layer. The Job Object caps CPU rate,
// job memory, active processes, and kills the tree on close.

#![allow(non_snake_case)]

#[cfg(windows)]
mod imp {
    use windows::Win32::Foundation::{CloseHandle, HANDLE};
    use windows::Win32::System::JobObjects::*;
    use windows::Win32::System::SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX};
    use windows::Win32::System::Threading::{OpenProcess, PROCESS_ALL_ACCESS};

    // Creation flags for a caged child process.
    pub const CREATE_SUSPENDED: u32 = 0x0000_0004;
    pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    pub const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
    pub const SUSPENDED_CREATION_FLAGS: u32 =
        CREATE_SUSPENDED | CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP;

    pub struct JobObject {
        handle: HANDLE,
        closed: bool,
    }

    // The job HANDLE is only used from our own synchronized code paths.
    unsafe impl Send for JobObject {}
    unsafe impl Sync for JobObject {}

    impl JobObject {
        pub fn new() -> Result<Self, String> {
            unsafe {
                let h = CreateJobObjectW(None, None).map_err(|e| e.to_string())?;
                Ok(JobObject { handle: h, closed: false })
            }
        }

        pub fn configure(&self, ram_bytes: i64, max_processes: i32, cpu_rate_pct: f64) -> Result<(), String> {
            unsafe {
                let mut ext = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
                ext.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                    | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
                    | JOB_OBJECT_LIMIT_JOB_MEMORY
                    | JOB_OBJECT_LIMIT_ACTIVE_PROCESS;
                ext.BasicLimitInformation.ActiveProcessLimit = max_processes.max(1) as u32;
                ext.JobMemoryLimit = ram_bytes.max(0) as usize;
                SetInformationJobObject(
                    self.handle,
                    JobObjectExtendedLimitInformation,
                    &ext as *const _ as *const core::ffi::c_void,
                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                )
                .map_err(|e| format!("SetInformationJobObject(ext): {e}"))?;

                let mut cpu = JOBOBJECT_CPU_RATE_CONTROL_INFORMATION::default();
                cpu.ControlFlags = JOB_OBJECT_CPU_RATE_CONTROL_ENABLE | JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP;
                let rate = ((cpu_rate_pct * 100.0).round() as u32).clamp(1, 10000);
                cpu.Anonymous.CpuRate = rate;
                SetInformationJobObject(
                    self.handle,
                    JobObjectCpuRateControlInformation,
                    &cpu as *const _ as *const core::ffi::c_void,
                    std::mem::size_of::<JOBOBJECT_CPU_RATE_CONTROL_INFORMATION>() as u32,
                )
                .map_err(|e| format!("SetInformationJobObject(cpu): {e}"))?;
            }
            Ok(())
        }

        // Open a process by pid and assign it to the job. Returns the handle.
        pub fn assign_pid(&self, pid: u32) -> Result<HANDLE, String> {
            unsafe {
                let h = OpenProcess(PROCESS_ALL_ACCESS, false, pid).map_err(|e| e.to_string())?;
                AssignProcessToJobObject(self.handle, h).map_err(|e| {
                    let _ = CloseHandle(h);
                    format!("AssignProcessToJobObject: {e}")
                })?;
                Ok(h)
            }
        }

        pub fn active_processes(&self) -> i32 {
            unsafe {
                let mut acc = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION::default();
                if QueryInformationJobObject(
                    self.handle,
                    JobObjectBasicAccountingInformation,
                    &mut acc as *mut _ as *mut core::ffi::c_void,
                    std::mem::size_of::<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION>() as u32,
                    None,
                )
                .is_ok()
                {
                    acc.ActiveProcesses as i32
                } else {
                    0
                }
            }
        }

        pub fn peak_job_memory(&self) -> i64 {
            unsafe {
                let mut ext = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
                if QueryInformationJobObject(
                    self.handle,
                    JobObjectExtendedLimitInformation,
                    &mut ext as *mut _ as *mut core::ffi::c_void,
                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                    None,
                )
                .is_ok()
                {
                    ext.PeakJobMemoryUsed as i64
                } else {
                    0
                }
            }
        }

        pub fn terminate(&self) {
            if !self.closed {
                unsafe {
                    let _ = TerminateJobObject(self.handle, 1);
                }
            }
        }

        pub fn close(&mut self) {
            if !self.closed {
                unsafe {
                    let _ = CloseHandle(self.handle);
                }
                self.closed = true;
            }
        }
    }

    impl Drop for JobObject {
        fn drop(&mut self) {
            self.close();
        }
    }

    // NtResumeProcess is not in the windows crate bindings; load it dynamically.
    pub fn resume_process(h: HANDLE) -> Result<(), String> {
        use windows::core::s;
        use windows::Win32::System::LibraryLoader::{GetModuleHandleA, GetProcAddress};
        unsafe {
            let ntdll = GetModuleHandleA(s!("ntdll.dll")).map_err(|e| e.to_string())?;
            let proc = GetProcAddress(ntdll, s!("NtResumeProcess"));
            let proc = proc.ok_or("NtResumeProcess not found")?;
            let func: extern "system" fn(HANDLE) -> i32 = std::mem::transmute(proc);
            let status = func(h);
            if status != 0 {
                return Err(format!("NtResumeProcess NTSTATUS=0x{:x}", status));
            }
            Ok(())
        }
    }

    pub fn resume_pid(pid: u32) {
        unsafe {
            if let Ok(h) = OpenProcess(PROCESS_ALL_ACCESS, false, pid) {
                let _ = resume_process(h);
                let _ = CloseHandle(h);
            }
        }
    }

    pub fn close_handle(h: HANDLE) {
        unsafe {
            let _ = CloseHandle(h);
        }
    }

    pub fn mem_gb() -> (f64, f64) {
        unsafe {
            let mut m = MEMORYSTATUSEX::default();
            m.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
            if GlobalMemoryStatusEx(&mut m).is_ok() {
                let gb = 1024.0 * 1024.0 * 1024.0;
                (m.ullTotalPhys as f64 / gb, m.ullAvailPhys as f64 / gb)
            } else {
                (0.0, 0.0)
            }
        }
    }
}

#[cfg(windows)]
pub use imp::*;
