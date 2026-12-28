import Foundation
import GRDB

// Hito M1 (§7): pila de deshacer vía tabla `corrections` (Cmd+Z), 1:1 con el contrato Windows
// en `src/visionai/core/catalog.py`: record_correction / peek_last_correction / undo_last.
// Kinds observados en Windows: "person_merge", "face_reject", "face_assign"; la UI puede añadir
// los suyos vía payload JSON (p.ej. papelera). Esta capa GRABA y EXTRAE; no aplica el inverso
// (eso pertenece a la UI, §7 M3 Cmd+Z).

/// Fila de `corrections` (DDL §4 literal). `payload` es el JSON TEXT crudo tal como lo guarda
/// Windows (`json.dumps`); decodificarlo corresponde al llamante.
public struct CorrectionRow: Sendable, Equatable {
    public var id: Int
    public var kind: String
    public var fileId: Int?
    public var personId: Int?
    /// JSON crudo (Windows hace aquí `json.loads`); la decodificación la decide el llamante.
    public var payload: String?
}

extension CatalogDB {

    // MARK: - Pila de deshacer (`corrections`, Cmd+Z — §7 M1)

    private func undoOptInt(_ v: Int?) -> String { v.map(String.init) ?? "NULL" }
    private func undoText(_ v: String?) -> String { v.map(CatalogSQL.quote) ?? "NULL" }
    private func undoNow() -> String { String(Date().timeIntervalSince1970) }

    /// Graba una corrección y devuelve su id (Windows `record_correction`). `payloadJSON` debe
    /// llegar ya serializado como texto JSON; se guarda tal cual en la columna TEXT.
    @discardableResult
    public func recordCorrection(
        kind: String, fileId: Int? = nil, personId: Int? = nil, payloadJSON: String? = nil
    ) throws -> Int {
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let sql = """
                INSERT INTO corrections(kind, file_id, person_id, payload, created_at) \
                VALUES(\(CatalogSQL.quote(kind)), \(undoOptInt(fileId)), \(undoOptInt(personId)), \
                        \(undoText(payloadJSON)), \(undoNow()))
                """
            try db.execute(sql: sql)
            return Int(db.lastInsertedRowID)
        }
    }

    private func lastCorrectionSQL(kind: String?) -> String {
        var sql = "SELECT id, kind, file_id, person_id, payload FROM corrections"
        if let kind { sql += " WHERE kind = \(CatalogSQL.quote(kind))" }
        return sql + " ORDER BY id DESC LIMIT 1"
    }

    private func decodeCorrection(_ row: Row) -> CorrectionRow {
        CorrectionRow(
            id: (row["id"] as Int?) ?? 0,
            kind: (row["kind"] as String?) ?? "",
            fileId: row["file_id"] as Int?,
            personId: row["person_id"] as Int?,
            payload: row["payload"] as String?)
    }

    /// Lee la última corrección (opcionalmente filtrada por `kind`) SIN borrarla — Windows
    /// `peek_last_correction`. nil si la pila está vacía. No sube la generación de facetas:
    /// `corrections` no afecta a las facetas agregadas sobre `files`.
    public func peekLastCorrection(kind: String? = nil) throws -> CorrectionRow? {
        try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            guard let row = try Row.fetchOne(db, sql: lastCorrectionSQL(kind: kind)) else { return nil }
            return decodeCorrection(row)
        }
    }

    /// Extrae y devuelve la última corrección — Windows `undo_last` (peek + DELETE por id), aquí
    /// en una sola transacción: estrictamente atómico. La operación inversa según `kind`
    /// pertenece a la UI (§7 M3, Cmd+Z). Nota: Windows quita "id" del resultado; aquí se conserva
    /// para diagnóstico.
    public func undoLastCorrection(kind: String? = nil) throws -> CorrectionRow? {
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            guard let row = try Row.fetchOne(db, sql: lastCorrectionSQL(kind: kind)) else { return nil }
            let entry = decodeCorrection(row)
            try db.execute(sql: "DELETE FROM corrections WHERE id = \(CatalogSQL.int(entry.id))")
            return entry
        }
    }
}