using Cxx = import "/include/c++.capnp";
$Cxx.namespace("cereal");

@0xb526ba661d550a59;

# custom.capnp: a home for empty structs reserved for custom forks
# These structs are guaranteed to remain reserved and empty in mainline
# cereal, so use these if you want custom events in your fork.

# DO rename the structs
# DON'T change the identifier (e.g. @0x81c2f05a394cf4af)

struct SelfdriveStateExt @0x81c2f05a394cf4af {
  alkaEnabled @0 :Bool;  # for the panda and driver monitoring
  alkaActive @1 :Bool;   # allowed to steer
}

struct PandaStateExt @0xaedffd8f31e7b55d {
  lateralAllowed @0 :Bool;
}

struct ModelExt @0xf35cc4560bbf6ec2 {
  leftEdgeDetected @0 :Bool;
  rightEdgeDetected @1 :Bool;
}

struct VehicleInfoExt @0xda96579883444c35 {
  # NaN when the car doesn't send it
  gearboxOilTemp @0 :Float32;     # deg C
  engineOilTemp @1 :Float32;      # deg C
  coolantTemp @2 :Float32;        # deg C
  intakeTemp @3 :Float32;         # deg C
  outsideTemp @4 :Float32;        # deg C
  boostPressure @5 :Float32;      # bar
  engineOilPressure @6 :Float32;  # bar
  gear @7 :Float32;
  fuelLiters @8 :Float32;
  engineRpm @9 :Float32;
  engineRpmLimit @10 :Float32;
  intakeVacuum @11 :Float32;       # mbar below the air pressure
  tankCapacity @12 :Float32;       # L
  lowFuel @13 :Float32;            # 0 or 1
  relativePressure @14 :Float32;   # bar, in the intake manifold. 0 is the air pressure
  wiper @15 :Float32;              # 0 or 1, the front wiper is moving
  rearFogLight @16 :Float32;       # 0 or 1
}

struct CustomReserved4 @0x80ae746ee2596b11 {
}

struct CustomReserved5 @0xa5cd762cd951a455 {
}

struct CustomReserved6 @0xf98d843bfd7004a3 {
}

struct CustomReserved7 @0xb86e6369214c01c8 {
}

struct CustomReserved8 @0xf416ec09499d9d19 {
}

struct CustomReserved9 @0xa1680744031fdb2d {
}

struct CustomReserved10 @0xcb9fd56c7057593a {
}

struct CustomReserved11 @0xc2243c65e0340384 {
}

struct CustomReserved12 @0x9ccdc8676701b412 {
}

struct CustomReserved13 @0xcd96dafb67a082d0 {
}

struct CustomReserved14 @0xb057204d7deadf3f {
}

struct CustomReserved15 @0xbd443b539493bc68 {
}

struct CustomReserved16 @0xfc6241ed8877b611 {
}

struct CustomReserved17 @0xa30662f84033036c {
}

struct CustomReserved18 @0xc86a3d38d13eb3ef {
}

struct CustomReserved19 @0xa4f1eb3323f5f582 {
}
