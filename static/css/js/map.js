// ============================================
//   map.js — Smart Health Hospital Finder
//   Google Maps + Places API Integration
// ============================================

let map;
let service;
let infoWindow;
let userMarker;
let markers = [];

// ── Initialize Map ──
function initMap() {

    // Default center: New Delhi, India
    const defaultLocation = { lat: 28.6139, lng: 77.2090 };

    map = new google.maps.Map(document.getElementById("map"), {
        zoom: 12,
        center: defaultLocation,
        mapTypeControl: false,
        fullscreenControl: false,
        streetViewControl: false,
        zoomControlOptions: {
            position: google.maps.ControlPosition.RIGHT_CENTER
        },
        styles: [
            { elementType: "geometry",        stylers: [{ color: "#0f172a" }] },
            { elementType: "labels.text.fill", stylers: [{ color: "#94a3b8" }] },
            { elementType: "labels.text.stroke",stylers: [{ color: "#1e293b" }] },
            { featureType: "road",  elementType: "geometry",        stylers: [{ color: "#1e293b" }] },
            { featureType: "road",  elementType: "geometry.stroke",  stylers: [{ color: "#334155" }] },
            { featureType: "road",  elementType: "labels.text.fill", stylers: [{ color: "#64748b" }] },
            { featureType: "water", elementType: "geometry",         stylers: [{ color: "#0d1b2a" }] },
            { featureType: "water", elementType: "labels.text.fill", stylers: [{ color: "#334155" }] },
            { featureType: "poi",   stylers: [{ visibility: "off" }] },
            { featureType: "transit", stylers: [{ visibility: "off" }] },
            { featureType: "administrative", elementType: "geometry", stylers: [{ color: "#334155" }] },
            { featureType: "administrative.country", elementType: "labels.text.fill", stylers: [{ color: "#64748b" }] },
            { featureType: "administrative.locality", elementType: "labels.text.fill", stylers: [{ color: "#94a3b8" }] },
        ]
    });

    infoWindow = new google.maps.InfoWindow();
    service    = new google.maps.places.PlacesService(map);

    // Auto-detect user location on load
    getUserLocation();
}

// ── Get User GPS Location ──
function getUserLocation() {
    if (!navigator.geolocation) {
        setStatus("Geolocation not supported by your browser.", "error");
        return;
    }

    setStatus("Detecting your location...", "loading");

    navigator.geolocation.getCurrentPosition(
        position => {
            const userLatLng = {
                lat: position.coords.latitude,
                lng: position.coords.longitude
            };

            // Place user marker
            placeUserMarker(userLatLng);

            // Center map on user
            map.setCenter(userLatLng);
            map.setZoom(14);

            setStatus("Location found! Searching nearby hospitals...", "success");

            // Search hospitals nearby
            searchNearbyHospitals(userLatLng);
        },
        error => {
            setStatus("Location access denied. Using default location.", "error");
        }
    );
}

// ── Place User Marker ──
function placeUserMarker(latLng) {
    if (userMarker) userMarker.setMap(null);

    userMarker = new google.maps.Marker({
        position: latLng,
        map: map,
        title: "You are here",
        zIndex: 999,
        icon: {
            path: google.maps.SymbolPath.CIRCLE,
            scale: 10,
            fillColor: "#0fcfb0",
            fillOpacity: 1,
            strokeColor: "#ffffff",
            strokeWeight: 2.5
        }
    });

    userMarker.addListener("click", () => {
        infoWindow.setContent(`
            <div style="font-family:Sora,sans-serif;padding:6px 4px;">
                <b style="color:#0fcfb0;">📍 You are here</b>
            </div>
        `);
        infoWindow.open(map, userMarker);
    });
}

// ── Search Nearby Hospitals ──
function searchNearbyHospitals(location, radius = 5000) {
    clearMarkers();

    const request = {
        location: new google.maps.LatLng(location.lat, location.lng),
        radius: radius,
        type: "hospital"
    };

    service.nearbySearch(request, (results, status) => {
        if (status === google.maps.places.PlacesServiceStatus.OK && results.length > 0) {

            // Sort by distance
            const sorted = results.map(place => ({
                ...place,
                dist: haversineDistance(
                    location.lat, location.lng,
                    place.geometry.location.lat(),
                    place.geometry.location.lng()
                )
            })).sort((a, b) => a.dist - b.dist);

            setStatus(`Found ${sorted.length} hospital(s) nearby.`, "success");

            // Render markers and sidebar
            renderHospitalMarkers(sorted, location);
            renderSidebarList(sorted);

        } else {
            setStatus("No hospitals found nearby. Try increasing the search radius.", "error");
        }
    });
}

// ── Search by City Name ──
function searchByCity(cityName) {
    if (!cityName) return;

    clearMarkers();
    setStatus(`Searching hospitals in ${cityName}...`, "loading");

    const geocoder = new google.maps.Geocoder();

    geocoder.geocode({ address: cityName + ", India" }, (results, status) => {
        if (status === "OK") {
            const location = {
                lat: results[0].geometry.location.lat(),
                lng: results[0].geometry.location.lng()
            };

            map.setCenter(location);
            map.setZoom(13);
            searchNearbyHospitals(location, 10000);

        } else {
            setStatus("City not found. Please try another city.", "error");
        }
    });
}

// ── Render Hospital Markers on Map ──
function renderHospitalMarkers(hospitals, userLocation) {
    hospitals.forEach((place, index) => {
        const marker = new google.maps.Marker({
            position: place.geometry.location,
            map: map,
            title: place.name,
            zIndex: 100 - index,
            icon: {
                path: google.maps.SymbolPath.CIRCLE,
                scale: 11,
                fillColor: "#f472b6",
                fillOpacity: 0.9,
                strokeColor: "#ffffff",
                strokeWeight: 2
            },
            animation: google.maps.Animation.DROP
        });

        marker.addListener("click", () => {
            infoWindow.setContent(buildInfoWindowContent(place));
            infoWindow.open(map, marker);
            highlightSidebarCard(index);
        });

        markers.push(marker);
    });
}

// ── Build InfoWindow HTML ──
function buildInfoWindowContent(place) {
    const name    = place.name || "Unnamed Hospital";
    const address = place.vicinity || "Address not available";
    const rating  = place.rating ? `⭐ ${place.rating} / 5` : "";
    const open    = place.opening_hours
        ? (place.opening_hours.isOpen() ? "🟢 Open now" : "🔴 Closed")
        : "";
    const dist    = place.dist ? formatDistance(place.dist) : "";

    return `
        <div style="
            font-family: Sora, sans-serif;
            padding: 8px 4px;
            min-width: 200px;
            max-width: 240px;
        ">
            <div style="font-weight:600;font-size:14px;color:#f472b6;margin-bottom:5px;">${name}</div>
            <div style="font-size:12px;color:#64748b;margin-bottom:5px;">${address}</div>
            ${dist   ? `<div style="font-size:12px;color:#0fcfb0;font-weight:600;margin-bottom:3px;">📍 ${dist} away</div>` : ""}
            ${rating ? `<div style="font-size:12px;color:#fbbf24;margin-bottom:3px;">${rating}</div>` : ""}
            ${open   ? `<div style="font-size:12px;margin-bottom:3px;">${open}</div>` : ""}
            <a href="https://www.google.com/maps/place/?q=place_id:${place.place_id}"
               target="_blank"
               style="display:inline-block;margin-top:8px;font-size:11px;
                      color:#3b82f6;text-decoration:none;font-weight:600;">
               View on Maps →
            </a>
        </div>
    `;
}

// ── Render Sidebar List ──
function renderSidebarList(hospitals) {
    const listEl = document.getElementById("hospitalList");
    if (!listEl) return;

    listEl.innerHTML = "";

    hospitals.forEach((place, index) => {
        const card = document.createElement("div");
        card.className = "hospital-card";
        card.id = `hcard-${index}`;
        card.innerHTML = `
            <div class="hcard-top">
                <div class="hcard-name">${index + 1}. ${place.name}</div>
                ${place.dist ? `<div class="hcard-dist">${formatDistance(place.dist)}</div>` : ""}
            </div>
            <div class="hcard-addr">${place.vicinity || "Address not available"}</div>
            ${place.rating ? `<div class="hcard-rating">⭐ ${place.rating}</div>` : ""}
            ${place.opening_hours
                ? `<div class="hcard-status ${place.opening_hours.isOpen() ? "open" : "closed"}">
                        ${place.opening_hours.isOpen() ? "● Open now" : "● Closed"}
                   </div>`
                : ""}
        `;

        card.addEventListener("click", () => {
            map.setCenter(place.geometry.location);
            map.setZoom(16);
            google.maps.event.trigger(markers[index], "click");
            highlightSidebarCard(index);
        });

        listEl.appendChild(card);
    });
}

// ── Highlight Active Sidebar Card ──
function highlightSidebarCard(index) {
    document.querySelectorAll(".hospital-card").forEach(c => c.classList.remove("active"));
    const card = document.getElementById(`hcard-${index}`);
    if (card) {
        card.classList.add("active");
        card.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
}

// ── Clear All Hospital Markers ──
function clearMarkers() {
    markers.forEach(m => m.setMap(null));
    markers = [];

    const listEl = document.getElementById("hospitalList");
    if (listEl) listEl.innerHTML = "";
}

// ── Set Status Message ──
function setStatus(message, type = "info") {
    const el = document.getElementById("mapStatus");
    if (!el) return;

    el.textContent = message;
    el.className   = `map-status ${type}`;
}

// ── Haversine Distance (meters) ──
function haversineDistance(lat1, lon1, lat2, lon2) {
    const R    = 6371000;
    const dLat = (lat2 - lat1) * Math.PI / 180;
    const dLon = (lon2 - lon1) * Math.PI / 180;
    const a    = Math.sin(dLat / 2) ** 2
               + Math.cos(lat1 * Math.PI / 180)
               * Math.cos(lat2 * Math.PI / 180)
               * Math.sin(dLon / 2) ** 2;
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

// ── Format Distance ──
function formatDistance(meters) {
    return meters < 1000
        ? `${Math.round(meters)} m`
        : `${(meters / 1000).toFixed(1)} km`;
}