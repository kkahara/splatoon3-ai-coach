import barnacleAndDime from "./assets/stages/barnacle_and_dime.jpg";
import bluefinDepot from "./assets/stages/bluefin_depot.jpg";
import brinewaterSprings from "./assets/stages/brinewater_springs.jpg";
import crablegCapital from "./assets/stages/crableg_capital.jpg";
import eeltailAlley from "./assets/stages/eeltail_alley.jpg";
import flounderHeights from "./assets/stages/flounder_heights.jpg";
import hagglefishMarket from "./assets/stages/hagglefish_market.jpg";
import hammerheadBridge from "./assets/stages/hammerhead_bridge.jpg";
import humpbackPumpTrack from "./assets/stages/humpback_pump_track.jpg";
import inkblotArtAcademy from "./assets/stages/inkblot_art_academy.jpg";
import lemuriaHub from "./assets/stages/lemuria_hub.jpg";
import mahiMahiResort from "./assets/stages/mahi_mahi_resort.jpg";
import makomart from "./assets/stages/makomart.jpg";
import mantaMaria from "./assets/stages/manta_maria.jpg";
import marlinAirport from "./assets/stages/marlin_airport.jpg";
import mincemeatMetalworks from "./assets/stages/mincemeat_metalworks.jpg";
import museumDalfonsino from "./assets/stages/museum_dalfonsino.jpg";
import roboRomEn from "./assets/stages/robo_rom_en.jpg";
import scorchGorge from "./assets/stages/scorch_gorge.jpg";
import shipshapeCargoCo from "./assets/stages/shipshape_cargo_co.jpg";
import sturgeonShipyard from "./assets/stages/sturgeon_shipyard.jpg";
import umamiRuins from "./assets/stages/umami_ruins.jpg";
import undertowSpillway from "./assets/stages/undertow_spillway.jpg";
import urchinUnderpass from "./assets/stages/urchin_underpass.jpg";
import wahooWorld from "./assets/stages/wahoo_world.jpg";

const STAGE_THUMBNAILS = {
  barnacle_and_dime: barnacleAndDime,
  bluefin_depot: bluefinDepot,
  brinewater_springs: brinewaterSprings,
  crableg_capital: crablegCapital,
  eeltail_alley: eeltailAlley,
  flounder_heights: flounderHeights,
  hagglefish_market: hagglefishMarket,
  hammerhead_bridge: hammerheadBridge,
  humpback_pump_track: humpbackPumpTrack,
  inkblot_art_academy: inkblotArtAcademy,
  lemuria_hub: lemuriaHub,
  mahi_mahi_resort: mahiMahiResort,
  makomart,
  manta_maria: mantaMaria,
  marlin_airport: marlinAirport,
  mincemeat_metalworks: mincemeatMetalworks,
  museum_dalfonsino: museumDalfonsino,
  robo_rom_en: roboRomEn,
  scorch_gorge: scorchGorge,
  shipshape_cargo_co: shipshapeCargoCo,
  sturgeon_shipyard: sturgeonShipyard,
  umami_ruins: umamiRuins,
  undertow_spillway: undertowSpillway,
  urchin_underpass: urchinUnderpass,
  wahoo_world: wahooWorld,
};

export function stageThumbnail(stageId) {
  return STAGE_THUMBNAILS[stageId] ?? null;
}
