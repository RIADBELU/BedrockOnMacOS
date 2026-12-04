// Compatibility for building the launcher with Swift 5.8 (the newest Swift that installs on macOS 13's Command
// Line Tools). Swift 5.9 added MainActor.assumeIsolated; newer compilers skip this file entirely.
#if compiler(<5.9)
import Dispatch
import SwiftUI

// macOS 14's zero-argument onChange(of:initial:_:), on top of macOS 13's onChange(of:perform:).
extension View {
    func onChange<V: Equatable>(of value: V, initial: Bool = false, _ action: @escaping () -> Void) -> some View {
        onChange(of: value, perform: { _ in action() })
            .onAppear { if initial { action() } }
    }

    /// onGeometryChange(for:of:action:) (back-deployed only through the macOS 15 SDK), from a GeometryReader.
    func onGeometryChange<T: Equatable>(for type: T.Type, of transform: @escaping (GeometryProxy) -> T,
                                        action: @escaping (T) -> Void) -> some View {
        background(GeometryReader { proxy in
            let value = transform(proxy)
            Color.clear
                .onAppear { action(value) }
                .onChange(of: value, perform: action)
        })
    }
}

// The scroll view coordinate space (macOS 14+). Global coordinates are close enough for the Enhancements
// page's scroll-into-view bookkeeping, the only user.
extension CoordinateSpace {
    static var scrollView: CoordinateSpace { .global }
}

extension GeometryProxy {
    func bounds(of space: CoordinateSpace) -> CGRect? { frame(in: space) }
}

extension MainActor {
    /// Runs `body` as main-actor-isolated code. The caller must already be on the main thread,
    /// as with Swift 5.9's MainActor.assumeIsolated, which this mirrors.
    static func assumeIsolated<T>(_ body: @MainActor () throws -> T, file: StaticString = #fileID,
                                  line: UInt = #line) rethrows -> T {
        dispatchPrecondition(condition: .onQueue(.main))
        typealias NonisolatedBody = () throws -> T
        return try withoutActuallyEscaping(body) { body in
            try unsafeBitCast(body, to: NonisolatedBody.self)()
        }
    }
}
#endif
