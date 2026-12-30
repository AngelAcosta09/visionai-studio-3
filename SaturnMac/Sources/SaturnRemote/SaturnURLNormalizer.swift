import Foundation

/// Puerto TCP por defecto del Servidor Saturn (`api_servidor.py`).
public let saturnDefaultServerPort = 8765

public enum SaturnURLNormalizer {
    /// Normaliza la dirección escrita por el usuario (IP sola, IP:puerto o URL completa).
    /// Ejemplos:
    /// - `"192.168.1.50"` -> `"http://192.168.1.50:8765"`
    /// - `"192.168.1.50:8765/"` -> `"http://192.168.1.50:8765"`
    /// - `"https://pc.tailnet.ts.net/"` -> `"https://pc.tailnet.ts.net"`
    public static func normalize(_ raw: String, defaultPort: Int = saturnDefaultServerPort) -> String? {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }

        let hadExplicitScheme = trimmed.lowercased().hasPrefix("http://") || trimmed.lowercased().hasPrefix("https://")
        guard hadExplicitScheme || !trimmed.contains("://") else { return nil } // p. ej. `ftp://`
        let candidate = hadExplicitScheme ? trimmed : "http://\(trimmed)"

        guard var components = URLComponents(string: candidate),
              let scheme = components.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              let host = components.host?.trimmingCharacters(in: .whitespacesAndNewlines),
              !host.isEmpty
        else {
            return nil
        }

        components.scheme = scheme
        // Si el usuario escribió una IP (LAN o Tailscale) o localhost sin puerto y sin HTTPS,
        // añadimos automáticamente el puerto estándar de Saturn (8765).
        if components.port == nil && scheme == "http" && (!hadExplicitScheme || isIPv4OrLocalhost(host)) {
            components.port = defaultPort
        }
        components.path = ""
        components.query = nil
        components.fragment = nil

        guard let out = components.string?.trimmingCharacters(in: CharacterSet(charactersIn: "/")),
              !out.isEmpty
        else {
            return nil
        }
        return out
    }

    private static func isIPv4OrLocalhost(_ host: String) -> Bool {
        let lower = host.lowercased()
        if lower == "localhost" { return true }
        let parts = lower.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 4 else { return false }
        return parts.allSatisfy { part in
            guard let n = Int(part), n >= 0, n <= 255 else { return false }
            return true
        }
    }
}
