// Blockintosh Native: PearRuntime is built without its GL/ANGLE module, because Minecraft renders with Metal.
// The input and graphics modules still ask that module two questions; without it the answers are "no change".
#import <UIKit/UIKit.h>

CGPoint PearGLMapTouchPoint(UITouch *touch, UIView *view, CGPoint point) {
    (void)touch;
    (void)view;
    return point;
}

BOOL PearGLCopyFixedLogicalSize(CGSize *size) {
    (void)size;
    return NO;
}
