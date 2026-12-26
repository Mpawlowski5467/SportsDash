//! Where this Mac is, for the Map's "Near me".
//!
//! In a browser the page asks `navigator.geolocation`. The web view library
//! under Tauri has no location support on macOS, so there that call is always
//! refused; this asks Core Location instead. macOS shows its own permission
//! dialog the first time (the words are in `Info.plist`), and nothing is asked
//! until the button is pressed. The answer goes to the page and nowhere else.

use std::cell::{Cell, RefCell};

use objc2::rc::Retained;
use objc2::runtime::ProtocolObject;
use objc2::{available, define_class, msg_send, DefinedClass, MainThreadMarker, MainThreadOnly};
use objc2_core_location::{
    kCLLocationAccuracyKilometer, CLAuthorizationStatus, CLLocation, CLLocationManager,
    CLLocationManagerDelegate,
};
use objc2_foundation::{NSArray, NSError, NSObject, NSObjectProtocol};
use tauri::async_runtime::{channel, Sender};
use tauri::AppHandle;

#[derive(Clone, serde::Serialize)]
pub struct Place {
    latitude: f64,
    longitude: f64,
}

type Answer = Result<Place, String>;

struct Asked {
    /// Taken by the first answer: Core Location may call back again.
    reply: RefCell<Option<Sender<Answer>>>,
    prompted: Cell<bool>,
}

define_class!(
    // SAFETY: NSObject has no subclassing requirements, and `Asked` has no Drop.
    #[unsafe(super(NSObject))]
    #[thread_kind = MainThreadOnly]
    #[ivars = Asked]
    struct Listener;

    unsafe impl NSObjectProtocol for Listener {}

    unsafe impl CLLocationManagerDelegate for Listener {
        // Called once as soon as the delegate is set, and again when the
        // person answers the dialog.
        #[unsafe(method(locationManagerDidChangeAuthorization:))]
        fn changed(&self, manager: &CLLocationManager) {
            match unsafe { manager.authorizationStatus() } {
                CLAuthorizationStatus::NotDetermined => {
                    if !self.ivars().prompted.replace(true) {
                        unsafe { manager.requestWhenInUseAuthorization() };
                    }
                }
                CLAuthorizationStatus::Denied | CLAuthorizationStatus::Restricted => {
                    self.answer(Err("location is turned off for SportsDash".into()));
                }
                _ => unsafe { manager.requestLocation() },
            }
        }

        #[unsafe(method(locationManager:didUpdateLocations:))]
        fn found(&self, _manager: &CLLocationManager, places: &NSArray<CLLocation>) {
            if let Some(place) = places.lastObject() {
                let at = unsafe { place.coordinate() };
                self.answer(Ok(Place {
                    latitude: at.latitude,
                    longitude: at.longitude,
                }));
            }
        }

        #[unsafe(method(locationManager:didFailWithError:))]
        fn failed(&self, _manager: &CLLocationManager, error: &NSError) {
            self.answer(Err(error.localizedDescription().to_string()));
        }
    }
);

impl Listener {
    fn new(reply: Sender<Answer>, main: MainThreadMarker) -> Retained<Self> {
        let this = Self::alloc(main).set_ivars(Asked {
            reply: RefCell::new(Some(reply)),
            prompted: Cell::new(false),
        });
        unsafe { msg_send![super(this), init] }
    }

    fn answer(&self, answer: Answer) {
        if let Some(reply) = self.ivars().reply.borrow_mut().take() {
            let _ = reply.try_send(answer);
        }
    }
}

thread_local! {
    /// The question being asked. The manager holds its delegate weakly, so
    /// both live here until the next one replaces them.
    static ASKING: RefCell<Option<(Retained<CLLocationManager>, Retained<Listener>)>> =
        const { RefCell::new(None) };
}

fn ask(reply: Sender<Answer>) {
    let main = MainThreadMarker::new().expect("location is asked for on the main thread");
    if !available!(macos = 11.0) {
        let _ = reply.try_send(Err("this macOS is too old to ask".into()));
        return;
    }
    let listener = Listener::new(reply, main);
    let manager = unsafe { CLLocationManager::new() };
    ASKING.with_borrow_mut(|asking| *asking = Some((manager.clone(), listener.clone())));
    unsafe {
        // The nearest stadium does not need a street address.
        manager.setDesiredAccuracy(kCLLocationAccuracyKilometer);
        manager.setDelegate(Some(ProtocolObject::from_ref(&*listener)));
    }
}

#[tauri::command]
pub async fn current_place(app: AppHandle) -> Answer {
    let (reply, mut answer) = channel(1);
    app.run_on_main_thread(move || ask(reply))
        .map_err(|error| error.to_string())?;
    answer
        .recv()
        .await
        .unwrap_or_else(|| Err("asked again before it was answered".into()))
}
