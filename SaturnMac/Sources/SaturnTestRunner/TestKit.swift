import Foundation

/// Fallo de aserción: detiene SOLO el test actual; el runner continua con el resto.
struct TestKitFailure: Error {}

enum TestKit {
    static func fail(_ message: String, file: StaticString = #filePath, line: UInt = #line) throws {
        let full = "\(file)"
        let short = full.components(separatedBy: "/").last ?? full
        print("  X [FAIL] \(short):\(line): \(message)")
        throw TestKitFailure()
    }
}

func XCTAssertEqual<T: Equatable>(_ lhs: T, _ rhs: T, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard lhs == rhs else { try TestKit.fail("XCTAssertEqual failed: (\(lhs)) no es igual a (\(rhs)) \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertNotEqual<T: Equatable>(_ lhs: T, _ rhs: T, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard lhs != rhs else { try TestKit.fail("XCTAssertNotEqual failed: (\(lhs)) == (\(rhs)) \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertTrue(_ expression: Bool, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard expression else { try TestKit.fail("XCTAssertTrue failed: condicion falsa \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertFalse(_ expression: Bool, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard !expression else { try TestKit.fail("XCTAssertFalse failed: condicion verdadera \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertNil(_ expression: Any?, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard expression == nil else { try TestKit.fail("XCTAssertNil failed: \(String(describing: expression)) no es nil \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertNotNil(_ expression: Any?, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard expression != nil else { try TestKit.fail("XCTAssertNotNil failed: valor nil \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertGreaterThan<T: Comparable>(_ lhs: T, _ rhs: T, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard lhs > rhs else { try TestKit.fail("XCTAssertGreaterThan failed: (\(lhs)) no es mayor que (\(rhs)) \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertLessThan<T: Comparable>(_ lhs: T, _ rhs: T, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard lhs < rhs else { try TestKit.fail("XCTAssertLessThan failed: (\(lhs)) no es menor que (\(rhs)) \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertGreaterThanOrEqual<T: Comparable>(_ lhs: T, _ rhs: T, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard lhs >= rhs else { try TestKit.fail("XCTAssertGreaterThanOrEqual failed: (\(lhs)) < (\(rhs)) \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTAssertLessThanOrEqual<T: Comparable>(_ lhs: T, _ rhs: T, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard lhs <= rhs else { try TestKit.fail("XCTAssertLessThanOrEqual failed: (\(lhs)) > (\(rhs)) \(message)", file: file, line: line); throw TestKitFailure() }
}
func XCTFail(_ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    try TestKit.fail("XCTFail: \(message)", file: file, line: line)
    throw TestKitFailure()
}


// Overload de igualdad flotante con tolerancia (eco del de XCTest para Doubles).
func XCTAssertEqual<T: FloatingPoint>(_ lhs: T, _ rhs: T, accuracy: T, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws {
    guard abs(lhs - rhs) <= accuracy else {
        try TestKit.fail("XCTAssertEqual(accuracy:) failed: |(\(lhs)) - (\(rhs))| > (\(accuracy)) \(message)", file: file, line: line)
        throw TestKitFailure()
    }
}

/// Desenvuelve un opcional; si es nil hace fallar el test (eco de XCTest).
func XCTUnwrap<T>(_ expression: T?, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) throws -> T {
    guard let value = expression else {
        let full = "\(file)"
        let short = full.components(separatedBy: "/").last ?? full
        print("  X [FAIL] \(short):\(line): XCTUnwrap failed: valor nil — \(message)")
        throw TestKitFailure()
    }
    return value
}
