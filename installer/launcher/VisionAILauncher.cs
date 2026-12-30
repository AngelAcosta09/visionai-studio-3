using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Saturn")]
[assembly: System.Reflection.AssemblyDescription("Saturn — Gestor local de fotos y videos con IA y Rust")]
[assembly: System.Reflection.AssemblyProduct("Saturn")]
[assembly: System.Reflection.AssemblyVersion("3.1.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("3.1.0.0")]

namespace VisionAILauncher
{
    internal static class Program
    {
        [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern int SetCurrentProcessExplicitAppUserModelID(string AppID);

        [STAThread]
        private static int Main(string[] args)
        {
            try
            {
                SetCurrentProcessExplicitAppUserModelID("Saturn.App");
            }
            catch
            {
                // Best-effort en versiones antiguas de Windows
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
            // Saturn.exe = copia del pythonw.exe base dentro de .venv\Scripts (la crea
            // setup_env.ps1). Al ejecutarse con ese nombre de imagen, el Administrador
            // de tareas muestra «Saturn» en lugar de «pythonw». El pyvenv.cfg del venv
            // (en la carpeta padre) mantiene el prefijo y site-packages correctos.
            string pythonwSaturn = Path.Combine(baseDir, ".venv", "Scripts", "Saturn.exe");
            string pythonw = File.Exists(pythonwSaturn)
                ? pythonwSaturn
                : Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
            string launcherPy = Path.Combine(baseDir, "launcher.pyw");
            string setupPs1 = Path.Combine(baseDir, "installer", "setup_env.ps1");

            bool forzarSetup = false;
            bool modoServer = false;
            var extraArgs = new System.Collections.Generic.List<string>();
            foreach (string a in args)
            {
                if (string.Equals(a, "--setup", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(a, "/setup", StringComparison.OrdinalIgnoreCase))
                {
                    forzarSetup = true;
                }
                else
                {
                    if (string.Equals(a, "--server", StringComparison.OrdinalIgnoreCase))
                    {
                        modoServer = true;
                    }
                    extraArgs.Add(a.Contains(" ") || a.Contains("\"") ? "\"" + a.Replace("\"", "\\\"") + "\"" : a);
                }
            }

            if (forzarSetup || !File.Exists(pythonw))
            {
                if (!File.Exists(setupPs1))
                {
                    MessageBox.Show(
                        "No se encontró el entorno de Python ni el asistente de configuración en:\n" + baseDir +
                        "\n\nVuelve a ejecutar el instalador de Saturn.",
                        "Saturn",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }

                try
                {
                    var psiSetup = new ProcessStartInfo
                    {
                        FileName = "powershell.exe",
                        Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \"" + setupPs1 + "\" -AppDir \"" + baseDir + "\" -LaunchAfter",
                        WorkingDirectory = baseDir,
                        UseShellExecute = false,
                        CreateNoWindow = true,
                    };
                    Process.Start(psiSetup);
                    return 0;
                }
                catch (Exception ex)
                {
                    MessageBox.Show(
                        "No se pudo iniciar el asistente de configuración:\n\n" + ex.Message,
                        "Saturn",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }
            }

            if (!File.Exists(launcherPy))
            {
                MessageBox.Show(
                    "Falta el archivo launcher.pyw en:\n" + baseDir,
                    "Saturn",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }

            try
            {
                string pythonCli = Path.Combine(baseDir, ".venv", "Scripts", "python.exe");
                string exeElegido = (modoServer && File.Exists(pythonCli)) ? pythonCli : pythonw;
                string argStr = "\"" + launcherPy + "\"" + (extraArgs.Count > 0 ? " " + string.Join(" ", extraArgs.ToArray()) : "");
                var psi = new ProcessStartInfo
                {
                    FileName = exeElegido,
                    Arguments = argStr,
                    WorkingDirectory = baseDir,
                    UseShellExecute = false,
                    CreateNoWindow = !modoServer,
                };
                psi.EnvironmentVariables["PYTHONPATH"] = Path.Combine(baseDir, "src");
                psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
                Process.Start(psi);
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "No se pudo abrir Saturn:\n\n" + ex.Message +
                    "\n\nPuedes reparar el entorno desde el Menú Inicio > Reparar entorno Saturn.",
                    "Saturn",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
