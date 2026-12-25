using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("VisionAI Studio 3")]
[assembly: System.Reflection.AssemblyDescription("Gestor local de fotos y videos con IA y Rust")]
[assembly: System.Reflection.AssemblyProduct("VisionAI Studio 3")]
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
                SetCurrentProcessExplicitAppUserModelID("VisionAI.Studio.3");
            }
            catch
            {
                // Best-effort en versiones antiguas de Windows
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
            string pythonw = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
            string launcherPy = Path.Combine(baseDir, "launcher.pyw");
            string setupPs1 = Path.Combine(baseDir, "installer", "setup_env.ps1");

            bool forzarSetup = false;
            foreach (string a in args)
            {
                if (string.Equals(a, "--setup", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(a, "/setup", StringComparison.OrdinalIgnoreCase))
                {
                    forzarSetup = true;
                }
            }

            if (forzarSetup || !File.Exists(pythonw))
            {
                if (!File.Exists(setupPs1))
                {
                    MessageBox.Show(
                        "No se encontró el entorno de Python ni el asistente de configuración en:\n" + baseDir +
                        "\n\nVuelve a ejecutar el instalador de VisionAI Studio 3.",
                        "VisionAI Studio 3",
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
                        "VisionAI Studio 3",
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
                    "VisionAI Studio 3",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }

            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = pythonw,
                    Arguments = "\"" + launcherPy + "\"",
                    WorkingDirectory = baseDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                psi.EnvironmentVariables["PYTHONPATH"] = Path.Combine(baseDir, "src");
                psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
                Process.Start(psi);
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "No se pudo abrir VisionAI Studio 3:\n\n" + ex.Message +
                    "\n\nPuedes reparar el entorno desde el Menú Inicio > Reparar entorno VisionAI.",
                    "VisionAI Studio 3",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
