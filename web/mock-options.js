/* 모의 옵션 분석. 실제 기록이 아니다. 옵션 문구도 게임 문구가 아닌 자리 표시다.
 * tests/options_fixture.py가 가짜 기록을 만들어 tracker/options_report.py로 계산한 것이다(고치지 말고 다시 만든다:
 * python tests/options_fixture.py). 모의 묶음 목록(mock-data.js)과는 다른 가짜 기록이라 묶음 번호가 맞지 않는다.
 * api.js의 모의 구현이 옵션 분석 화면을 처음 열 때 읽는다.
 */
window.TrackerMockOptions = {
 "priced": {
  "generated_at": "모의 데이터",
  "settings": {
   "min_runs": 10,
   "min_batches": {
    "tablet": 4,
    "waystone": 2
   },
   "bootstrap_unit": "batch",
   "bootstrap_reps": 400,
   "bootstrap_cap": 100,
   "seed": 20261210,
   "level": 0.95
  },
  "masters": [
   {
    "id": "doryani",
    "name": "도리아니"
   },
   {
    "id": "jado",
    "name": "자도"
   },
   {
    "id": "hilda",
    "name": "힐다"
   }
  ],
  "leagues": {
   "Standard": {
    "priced": true,
    "unanalyzed_runs": 6,
    "all": {
     "runs": 234,
     "batches": 24,
     "seconds": 55566.81815290248,
     "divine": 692.486,
     "chaos": 4154.916,
     "divine_per_hour": 44.86399766746017,
     "chaos_per_hour": 269.183986004761,
     "seconds_per_run": 237.4650348414636,
     "divine_per_run": 2.9593418803418805,
     "chaos_per_run": 17.75605128205128
    },
    "waystone_registered": {
     "runs": 165,
     "batches": 24,
     "seconds": 38730.45841204235,
     "divine": 502.118,
     "chaos": 3012.708,
     "divine_per_hour": 46.671918539388116,
     "chaos_per_hour": 280.0315112363287,
     "seconds_per_run": 234.73005098207486,
     "divine_per_run": 3.043139393939394,
     "chaos_per_run": 18.258836363636362
    },
    "options": [
     {
      "id": 1,
      "kind": "tablet",
      "label": "모의 옵션 마: 정예 몬스터 #% 증가",
      "template": "모의 옵션 마: 정예 몬스터 #% 증가",
      "ranges": [
       [
        9,
        16
       ]
      ],
      "with": {
       "runs": 79,
       "batches": 8,
       "seconds": 18559.517623850148,
       "divine": 266.0715,
       "chaos": 1596.429,
       "divine_per_hour": 51.61003747042935,
       "chaos_per_hour": 309.6602248225761,
       "seconds_per_run": 234.93060283354617,
       "divine_per_run": 3.3679936708860763,
       "chaos_per_run": 20.20796202531646
      },
      "without": {
       "runs": 155,
       "batches": 16,
       "seconds": 37007.30052905233,
       "divine": 426.41450000000003,
       "chaos": 2558.487,
       "divine_per_hour": 41.48079373676247,
       "chaos_per_hour": 248.8847624205748,
       "seconds_per_run": 238.75677760678923,
       "divine_per_run": 2.751061290322581,
       "chaos_per_run": 16.506367741935485
      },
      "diff": 10.129243733666875,
      "ratio": 1.2441911743045988,
      "interval": [
       1.5375942163700989,
       17.97550904702497
      ],
      "clear": true,
      "few": false,
      "top_excluded": {
       "with_run": 115,
       "with_run_divine": 12.3445,
       "without_run": 162,
       "without_run_divine": 8.221499999999999,
       "with_divine_per_hour": 50.05169688969938,
       "without_divine_per_hour": 40.92899562958502,
       "diff": 9.122701260114361
      },
      "per_run_seconds": {
       "diff": -3.8261747732430536,
       "ratio": 0.9839745920028105,
       "interval": [
        -14.805923656555738,
        6.742491509639361
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": 0.6169323805634952,
       "ratio": 1.2242525031098654,
       "interval": [
        0.05549590341758541,
        1.1522325100165498
       ],
       "clear": true
      }
     },
     {
      "id": 13,
      "kind": "waystone",
      "label": "모의 경로석 옵션 나: 희귀 몬스터 #% 증가",
      "template": "모의 경로석 옵션 나: 희귀 몬스터 #% 증가",
      "ranges": [
       [
        20,
        40
       ]
      ],
      "with": {
       "runs": 89,
       "batches": 23,
       "seconds": 20855.230486858032,
       "divine": 295.9335,
       "chaos": 1775.601,
       "divine_per_hour": 51.0836166817403,
       "chaos_per_hour": 306.50170009044183,
       "seconds_per_run": 234.3284324366071,
       "divine_per_run": 3.3250955056179774,
       "chaos_per_run": 19.950573033707865
      },
      "without": {
       "runs": 76,
       "batches": 24,
       "seconds": 17875.22792518432,
       "divine": 206.1845,
       "chaos": 1237.107,
       "divine_per_hour": 41.524740445643644,
       "chaos_per_hour": 249.14844267386184,
       "seconds_per_run": 235.20036743663582,
       "divine_per_run": 2.712953947368421,
       "chaos_per_run": 16.277723684210525
      },
      "diff": 9.558876236096658,
      "ratio": 1.2301971338895985,
      "interval": [
       0.7024291336859901,
       17.407406742166184
      ],
      "clear": true,
      "few": false,
      "top_excluded": {
       "with_run": 162,
       "with_run_divine": 8.221499999999999,
       "without_run": 115,
       "without_run_divine": 12.3445,
       "with_divine_per_hour": 50.20417610945531,
       "without_divine_per_hour": 39.72767613671092,
       "diff": 10.476499972744392
      },
      "per_run_seconds": {
       "diff": -0.8719350000287136,
       "ratio": 0.9962927991587275,
       "interval": [
        -14.397688651968267,
        11.97093298751328
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": 0.6121415582495562,
       "ratio": 1.2256365460399121,
       "interval": [
        0.03277300061133745,
        1.1641507479145312
       ],
       "clear": true
      }
     },
     {
      "id": 4,
      "kind": "tablet",
      "label": "모의 옵션 나: 아이템 수량 #% 증가",
      "template": "모의 옵션 나: 아이템 수량 #% 증가",
      "ranges": [
       [
        6,
        12
       ]
      ],
      "with": {
       "runs": 127,
       "batches": 13,
       "seconds": 29735.724706641773,
       "divine": 397.936,
       "chaos": 2387.616,
       "divine_per_hour": 48.17671720238993,
       "chaos_per_hour": 289.0603032143396,
       "seconds_per_run": 234.13956461922655,
       "divine_per_run": 3.133354330708661,
       "chaos_per_run": 18.80012598425197
      },
      "without": {
       "runs": 107,
       "batches": 11,
       "seconds": 25831.093446260707,
       "divine": 294.55,
       "chaos": 1767.3,
       "divine_per_hour": 41.050527040445516,
       "chaos_per_hour": 246.30316224267307,
       "seconds_per_run": 241.41208828281034,
       "divine_per_run": 2.7528037383177573,
       "chaos_per_run": 16.51682242990654
      },
      "diff": 7.126190161944415,
      "ratio": 1.173595582705266,
      "interval": [
       0.16780835641113423,
       13.806940799884385
      ],
      "clear": true,
      "few": false,
      "top_excluded": {
       "with_run": 115,
       "with_run_divine": 12.3445,
       "without_run": 162,
       "without_run_divine": 8.221499999999999,
       "with_divine_per_hour": 47.17407697474732,
       "without_divine_per_hour": 40.2541274173912,
       "diff": 6.919949557356119
      },
      "per_run_seconds": {
       "diff": -7.272523663583797,
       "ratio": 0.9698750641887321,
       "interval": [
        -18.851982742299743,
        5.7681061183589
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": 0.38055059239090383,
       "ratio": 1.1382410911078822,
       "interval": [
        -0.1277279698690275,
        0.8692901671080864
       ],
       "clear": false
      }
     },
     {
      "id": 0,
      "kind": "tablet_type",
      "label": "모의 서판 나",
      "template": "모의 서판 종류 나: 지도에 모의 제단 #개 추가",
      "ranges": [],
      "with": {
       "runs": 126,
       "batches": 13,
       "seconds": 29740.751128054366,
       "divine": 392.2915,
       "chaos": 2353.7490000000003,
       "divine_per_hour": 47.48533061318109,
       "chaos_per_hour": 284.9119836790866,
       "seconds_per_run": 236.03770736551084,
       "divine_per_run": 3.113424603174603,
       "chaos_per_run": 18.680547619047623
      },
      "without": {
       "runs": 108,
       "batches": 11,
       "seconds": 25826.067024848115,
       "divine": 300.1945,
       "chaos": 1801.1670000000001,
       "divine_per_hour": 41.845326234158016,
       "chaos_per_hour": 251.0719574049481,
       "seconds_per_run": 239.13025023007515,
       "divine_per_run": 2.7795787037037036,
       "chaos_per_run": 16.677472222222224
      },
      "diff": 5.640004379023075,
      "ratio": 1.134782182064079,
      "interval": [
       -2.5569302836412984,
       12.945384532853318
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 162,
       "with_run_divine": 8.221499999999999,
       "without_run": 115,
       "without_run_divine": 12.3445,
       "with_divine_per_hour": 46.843299402887624,
       "without_divine_per_hour": 40.61212579553937,
       "diff": 6.2311736073482535
      },
      "per_run_seconds": {
       "diff": -3.092542864564308,
       "ratio": 0.9870675380400896,
       "interval": [
        -15.386808202599331,
        9.51703520378937
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": 0.33384589947089927,
       "ratio": 1.1201066546617513,
       "interval": [
        -0.2670155504435899,
        0.8639424083542637
       ],
       "clear": false
      }
     },
     {
      "id": 9,
      "kind": "waystone",
      "label": "모의 경로석 옵션 라: 플레이어 회복 #% 감소",
      "template": "모의 경로석 옵션 라: 플레이어 회복 #% 감소",
      "ranges": [
       [
        20,
        48
       ]
      ],
      "with": {
       "runs": 102,
       "batches": 24,
       "seconds": 24200.3363149838,
       "divine": 326.892,
       "chaos": 1961.352,
       "divine_per_hour": 48.62788618649772,
       "chaos_per_hour": 291.76731711898634,
       "seconds_per_run": 237.25819916650784,
       "divine_per_run": 3.204823529411765,
       "chaos_per_run": 19.228941176470588
      },
      "without": {
       "runs": 63,
       "batches": 24,
       "seconds": 14530.122097058551,
       "divine": 175.226,
       "chaos": 1051.356,
       "divine_per_hour": 43.41419815926396,
       "chaos_per_hour": 260.4851889555838,
       "seconds_per_run": 230.63685868346906,
       "divine_per_run": 2.7813650793650795,
       "chaos_per_run": 16.688190476190478
      },
      "diff": 5.213688027233758,
      "ratio": 1.1200917729289268,
      "interval": [
       -4.186938303414534,
       15.509312867606424
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 115,
       "with_run_divine": 12.3445,
       "without_run": 188,
       "without_run_divine": 7.1995,
       "with_divine_per_hour": 47.398789073419174,
       "without_divine_per_hour": 42.571021159979836,
       "diff": 4.827767913439338
      },
      "per_run_seconds": {
       "diff": 6.621340483038779,
       "ratio": 1.0287089432315155,
       "interval": [
        -13.582824305084621,
        24.435920311758373
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": 0.42345845004668536,
       "ratio": 1.152248424052031,
       "interval": [
        -0.3187450344860618,
        1.1872185152298635
       ],
       "clear": false
      }
     },
     {
      "id": 11,
      "kind": "waystone",
      "label": "모의 경로석 옵션 가: 몬스터 무리 규모 #% 증가",
      "template": "모의 경로석 옵션 가: 몬스터 무리 규모 #% 증가",
      "ranges": [
       [
        10,
        30
       ]
      ],
      "with": {
       "runs": 102,
       "batches": 24,
       "seconds": 23912.59636312437,
       "divine": 321.6745,
       "chaos": 1930.047,
       "divine_per_hour": 48.42753929413521,
       "chaos_per_hour": 290.56523576481123,
       "seconds_per_run": 234.43721924631734,
       "divine_per_run": 3.153671568627451,
       "chaos_per_run": 18.922029411764708
      },
      "without": {
       "runs": 63,
       "batches": 23,
       "seconds": 14817.862048917983,
       "divine": 180.4435,
       "chaos": 1082.661,
       "divine_per_hour": 43.838753381256794,
       "chaos_per_hour": 263.03252028754076,
       "seconds_per_run": 235.20415950663465,
       "divine_per_run": 2.8641825396825396,
       "chaos_per_run": 17.18509523809524
      },
      "diff": 4.588785912878414,
      "ratio": 1.1046741879945963,
      "interval": [
       -3.846631672976262,
       12.39996685289877
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 115,
       "with_run_divine": 12.3445,
       "without_run": 162,
       "without_run_divine": 8.221499999999999,
       "with_divine_per_hour": 47.18082644395655,
       "without_divine_per_hour": 42.484181148404666,
       "diff": 4.696645295551882
      },
      "per_run_seconds": {
       "diff": -0.7669402603173125,
       "ratio": 0.9967392572396422,
       "interval": [
        -14.456490195775501,
        15.284076336746454
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": 0.28948902894491146,
       "ratio": 1.1010721296335386,
       "interval": [
        -0.1998858465517383,
        0.829763822062028
       ],
       "clear": false
      }
     },
     {
      "id": 6,
      "kind": "tablet",
      "label": "모의 옵션 가: 몬스터 수 #% 증가",
      "template": "모의 옵션 가: 몬스터 수 #% 증가",
      "ranges": [
       [
        11,
        20
       ]
      ],
      "with": {
       "runs": 98,
       "batches": 10,
       "seconds": 23484.2460422087,
       "divine": 309.931,
       "chaos": 1859.586,
       "divine_per_hour": 47.51064172955085,
       "chaos_per_hour": 285.0638503773051,
       "seconds_per_run": 239.63516369600714,
       "divine_per_run": 3.162561224489796,
       "chaos_per_run": 18.975367346938775
      },
      "without": {
       "runs": 136,
       "batches": 14,
       "seconds": 32082.57211069378,
       "divine": 382.555,
       "chaos": 2295.33,
       "divine_per_hour": 42.926670444261276,
       "chaos_per_hour": 257.56002266556766,
       "seconds_per_run": 235.90126551980723,
       "divine_per_run": 2.812904411764706,
       "chaos_per_run": 16.877426470588233
      },
      "diff": 4.5839712852895715,
      "ratio": 1.1067860898096369,
      "interval": [
       -3.7955766307405483,
       12.673159425158707
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 162,
       "with_run_divine": 8.221499999999999,
       "without_run": 115,
       "without_run_divine": 12.3445,
       "with_divine_per_hour": 46.696160353468535,
       "without_divine_per_hour": 41.94685831009488,
       "diff": 4.749302043373653
      },
      "per_run_seconds": {
       "diff": 3.733898176199915,
       "ratio": 1.015828224439459,
       "interval": [
        -9.50243170869689,
        15.506680785824278
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": 0.34965681272508986,
       "ratio": 1.124304548445615,
       "interval": [
        -0.19781003142392936,
        0.854614740638084
       ],
       "clear": false
      }
     },
     {
      "id": 3,
      "kind": "tablet_type",
      "label": "모의 서판 가",
      "template": "모의 서판 종류 가: 지도에 모의 상자 #개 추가",
      "ranges": [],
      "with": {
       "runs": 118,
       "batches": 12,
       "seconds": 28192.925453088115,
       "divine": 367.33050000000003,
       "chaos": 2203.983,
       "divine_per_hour": 46.90502240359565,
       "chaos_per_hour": 281.4301344215739,
       "seconds_per_run": 238.92309706006878,
       "divine_per_run": 3.112970338983051,
       "chaos_per_run": 18.677822033898305
      },
      "without": {
       "runs": 116,
       "batches": 12,
       "seconds": 27373.892699814365,
       "divine": 325.1555,
       "chaos": 1950.933,
       "divine_per_hour": 42.76190503252532,
       "chaos_per_hour": 256.5714301951519,
       "seconds_per_run": 235.98183361908934,
       "divine_per_run": 2.803064655172414,
       "chaos_per_run": 16.818387931034483
      },
      "diff": 4.143117371070332,
      "ratio": 1.0968880448127607,
      "interval": [
       -3.154791493022998,
       11.648259737831125
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 115,
       "with_run_divine": 12.3445,
       "without_run": 172,
       "without_run_divine": 7.6355,
       "with_divine_per_hour": 45.83276412532957,
       "without_divine_per_hour": 42.18674554937,
       "diff": 3.646018575959566
      },
      "per_run_seconds": {
       "diff": 2.9412634409794407,
       "ratio": 1.0124639401087419,
       "interval": [
        -10.637012411014249,
        13.584041595200638
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": 0.3099056838106371,
       "ratio": 1.1105595917093019,
       "interval": [
        -0.20211359809080143,
        0.805682256658342
       ],
       "clear": false
      }
     },
     {
      "id": 7,
      "kind": "tablet",
      "label": "모의 옵션 라: 모의 상자에서 #~#개 추가로 나옴",
      "template": "모의 옵션 라: 모의 상자에서 #~#개 추가로 나옴",
      "ranges": [
       [
        1,
        2
       ],
       [
        3,
        5
       ]
      ],
      "with": {
       "runs": 80,
       "batches": 8,
       "seconds": 18928.887359798435,
       "divine": 234.315,
       "chaos": 1405.89,
       "divine_per_hour": 44.56331658412819,
       "chaos_per_hour": 267.3798995047691,
       "seconds_per_run": 236.61109199748043,
       "divine_per_run": 2.9289375,
       "chaos_per_run": 17.573625
      },
      "without": {
       "runs": 154,
       "batches": 16,
       "seconds": 36637.930793104046,
       "divine": 458.171,
       "chaos": 2749.0260000000003,
       "divine_per_hour": 45.01934373189141,
       "chaos_per_hour": 270.1160623913485,
       "seconds_per_run": 237.90864151366264,
       "divine_per_run": 2.9751363636363637,
       "chaos_per_run": 17.850818181818184
      },
      "diff": -0.45602714776322273,
      "ratio": 0.989870417692469,
      "interval": [
       -8.73019250301011,
       7.541791064628352
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 162,
       "with_run_divine": 8.221499999999999,
       "without_run": 115,
       "without_run_divine": 12.3445,
       "with_divine_per_hour": 43.5151457265283,
       "without_divine_per_hour": 44.18025580410717,
       "diff": -0.6651100775788663
      },
      "per_run_seconds": {
       "diff": -1.2975495161822153,
       "ratio": 0.9945460177153435,
       "interval": [
        -14.08869855866591,
        10.722533805654425
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": -0.04619886363636372,
       "ratio": 0.9844716819702687,
       "interval": [
        -0.6073034713211769,
        0.5038768458320155
       ],
       "clear": false
      }
     },
     {
      "id": 10,
      "kind": "waystone",
      "label": "모의 경로석 옵션 다: 몬스터 생명력 #% 증가",
      "template": "모의 경로석 옵션 다: 몬스터 생명력 #% 증가",
      "ranges": [
       [
        20,
        40
       ]
      ],
      "with": {
       "runs": 90,
       "batches": 24,
       "seconds": 20211.67904558313,
       "divine": 258.349,
       "chaos": 1550.094,
       "divine_per_hour": 46.015791063298416,
       "chaos_per_hour": 276.0947463797905,
       "seconds_per_run": 224.57421161759032,
       "divine_per_run": 2.870544444444444,
       "chaos_per_run": 17.223266666666667
      },
      "without": {
       "runs": 75,
       "batches": 24,
       "seconds": 18518.779366459225,
       "divine": 243.769,
       "chaos": 1462.614,
       "divine_per_hour": 47.38802610227277,
       "chaos_per_hour": 284.3281566136366,
       "seconds_per_run": 246.91705821945632,
       "divine_per_run": 3.250253333333333,
       "chaos_per_run": 19.50152
      },
      "diff": -1.3722350389743525,
      "ratio": 0.9710425786460741,
      "interval": [
       -7.436156894943932,
       5.063933410033236
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 162,
       "with_run_divine": 8.221499999999999,
       "without_run": 115,
       "without_run_divine": 12.3445,
       "with_divine_per_hour": 45.051185055580675,
       "without_divine_per_hour": 45.75431034219267,
       "diff": -0.7031252866119928
      },
      "per_run_seconds": {
       "diff": -22.342846601866,
       "ratio": 0.9095127458467936,
       "interval": [
        -40.59716606000723,
        -2.992459425092484
       ],
       "clear": true
      },
      "per_run_divine": {
       "diff": -0.3797088888888891,
       "ratio": 0.8831756020385418,
       "interval": [
        -0.909424946337875,
        0.11193513455176433
       ],
       "clear": false
      }
     },
     {
      "id": 5,
      "kind": "tablet",
      "label": "모의 옵션 바: 이동 속도 #% 감소",
      "template": "모의 옵션 바: 이동 속도 #% 감소",
      "ranges": [
       [
        6,
        10
       ]
      ],
      "with": {
       "runs": 118,
       "batches": 12,
       "seconds": 28175.21584080963,
       "divine": 336.868,
       "chaos": 2021.208,
       "divine_per_hour": 43.042254116238624,
       "chaos_per_hour": 258.25352469743177,
       "seconds_per_run": 238.7730156000816,
       "divine_per_run": 2.854813559322034,
       "chaos_per_run": 17.128881355932204
      },
      "without": {
       "runs": 116,
       "batches": 12,
       "seconds": 27391.60231209285,
       "divine": 355.618,
       "chaos": 2133.708,
       "divine_per_hour": 46.73785729704487,
       "chaos_per_hour": 280.42714378226924,
       "seconds_per_run": 236.1345026904556,
       "divine_per_run": 3.0656724137931035,
       "chaos_per_run": 18.39403448275862
      },
      "diff": -3.695603180806245,
      "ratio": 0.9209291269533678,
      "interval": [
       -11.102586649490338,
       4.44445937318533
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 162,
       "with_run_divine": 8.221499999999999,
       "without_run": 115,
       "without_run_divine": 12.3445,
       "with_divine_per_hour": 42.32862185445118,
       "without_divine_per_hour": 45.6319579118959,
       "diff": -3.3033360574447244
      },
      "per_run_seconds": {
       "diff": 2.6385129096260016,
       "ratio": 1.01117377121752,
       "interval": [
        -7.721196707363847,
        15.132930056211947
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": -0.21085885447106945,
       "ratio": 0.9312193783254952,
       "interval": [
        -0.677920042155062,
        0.3391749493535459
       ],
       "clear": false
      }
     },
     {
      "id": 2,
      "kind": "tablet",
      "label": "모의 옵션 다: 몬스터 피해 #% 증가",
      "template": "모의 옵션 다: 몬스터 피해 #% 증가",
      "ranges": [
       [
        15,
        30
       ]
      ],
      "with": {
       "runs": 116,
       "batches": 12,
       "seconds": 27135.798184935495,
       "divine": 322.1845,
       "chaos": 1933.107,
       "divine_per_hour": 42.74295497391713,
       "chaos_per_hour": 256.45772984350276,
       "seconds_per_run": 233.92929469771977,
       "divine_per_run": 2.7774525862068966,
       "chaos_per_run": 16.66471551724138
      },
      "without": {
       "runs": 118,
       "batches": 12,
       "seconds": 28431.019967966986,
       "divine": 370.30150000000003,
       "chaos": 2221.809,
       "divine_per_hour": 46.88841277949146,
       "chaos_per_hour": 281.33047667694876,
       "seconds_per_run": 240.9408471861609,
       "divine_per_run": 3.138148305084746,
       "chaos_per_run": 18.828889830508476
      },
      "diff": -4.145457805574331,
      "ratio": 0.9115888647144074,
      "interval": [
       -11.683792845204392,
       3.885140211280201
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 115,
       "with_run_divine": 12.3445,
       "without_run": 162,
       "without_run_divine": 8.221499999999999,
       "with_divine_per_hour": 41.580338345482716,
       "without_divine_per_hour": 46.21182517774549,
       "diff": -4.631486832262773
      },
      "per_run_seconds": {
       "diff": -7.01155248844114,
       "ratio": 0.9708992785145155,
       "interval": [
        -18.961245980490414,
        4.945075058646174
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": -0.36069571887784946,
       "ratio": 0.8850609710530845,
       "interval": [
        -0.8535609904053842,
        0.20133310257359355
       ],
       "clear": false
      }
     },
     {
      "id": 12,
      "kind": "waystone",
      "label": "모의 경로석 옵션 마: 몬스터가 #% 확률로 추가 투사체",
      "template": "모의 경로석 옵션 마: 몬스터가 #% 확률로 추가 투사체",
      "ranges": [
       [
        10,
        20
       ]
      ],
      "with": {
       "runs": 106,
       "batches": 24,
       "seconds": 24914.80404335093,
       "divine": 311.5215,
       "chaos": 1869.1290000000001,
       "divine_per_hour": 45.01249129026528,
       "chaos_per_hour": 270.0749477415917,
       "seconds_per_run": 235.04532116368802,
       "divine_per_run": 2.938882075471698,
       "chaos_per_run": 17.63329245283019
      },
      "without": {
       "runs": 59,
       "batches": 22,
       "seconds": 13815.654368691421,
       "divine": 190.5965,
       "chaos": 1143.579,
       "divine_per_hour": 49.66448795613507,
       "chaos_per_hour": 297.9869277368104,
       "seconds_per_run": 234.16363336765122,
       "divine_per_run": 3.2304491525423726,
       "chaos_per_run": 19.382694915254238
      },
      "diff": -4.651996665869788,
      "ratio": 0.9063315286774214,
      "interval": [
       -13.722592633652521,
       4.060342455820334
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 162,
       "with_run_divine": 8.221499999999999,
       "without_run": 115,
       "without_run_divine": 12.3445,
       "with_divine_per_hour": 44.22251492939756,
       "without_divine_per_hour": 47.514115144963895,
       "diff": -3.2916002155663335
      },
      "per_run_seconds": {
       "diff": 0.8816877960368004,
       "ratio": 1.0037652635610266,
       "interval": [
        -9.542080856066043,
        13.384782439913703
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": -0.2915670770706744,
       "ratio": 0.9097441057565601,
       "interval": [
        -0.9025370159859685,
        0.3019023659908701
       ],
       "clear": false
      }
     },
     {
      "id": 8,
      "kind": "tablet_type",
      "label": "모의 서판 다",
      "template": "모의 서판 종류 다: 지도에 모의 균열 #개 추가",
      "ranges": [],
      "with": {
       "runs": 79,
       "batches": 8,
       "seconds": 18492.906597056968,
       "divine": 212.145,
       "chaos": 1272.8700000000001,
       "divine_per_hour": 41.298105086495255,
       "chaos_per_hour": 247.78863051897153,
       "seconds_per_run": 234.08742527920214,
       "divine_per_run": 2.685379746835443,
       "chaos_per_run": 16.11227848101266
      },
      "without": {
       "runs": 155,
       "batches": 16,
       "seconds": 37073.911555845516,
       "divine": 480.341,
       "chaos": 2882.0460000000003,
       "divine_per_hour": 46.64270716067318,
       "chaos_per_hour": 279.8562429640391,
       "seconds_per_run": 239.18652616674527,
       "divine_per_run": 3.098974193548387,
       "chaos_per_run": 18.593845161290325
      },
      "diff": -5.344602074177928,
      "ratio": 0.8854139821737399,
      "interval": [
       -14.73180180182076,
       2.2035030866087757
      ],
      "clear": false,
      "few": false,
      "top_excluded": {
       "with_run": 172,
       "with_run_divine": 7.6355,
       "without_run": 115,
       "without_run_divine": 12.3445,
       "with_divine_per_hour": 40.42014031054627,
       "without_divine_per_hour": 45.8272603181159,
       "diff": -5.407120007569624
      },
      "per_run_seconds": {
       "diff": -5.0991008875431305,
       "ratio": 0.9786814877524147,
       "interval": [
        -17.197122356006016,
        7.0273303023406655
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": -0.4135944467129442,
       "ratio": 0.8665382733505856,
       "interval": [
        -0.9946823069650288,
        0.075388561318402
       ],
       "clear": false
      }
     }
    ],
    "combos": [
     {
      "runs": 40,
      "batches": 4,
      "seconds": 9731.550020912373,
      "divine": 144.2335,
      "chaos": 865.4010000000001,
      "divine_per_hour": 53.35641278976019,
      "chaos_per_hour": 320.13847673856117,
      "seconds_per_run": 243.28875052280932,
      "divine_per_run": 3.6058375,
      "chaos_per_run": 21.635025000000002,
      "label": "모의 서판 가 + 모의 서판 나",
      "batch_ids": [
       14,
       16,
       17,
       20
      ],
      "batch_names": [
       null,
       null,
       null,
       null
      ],
      "unanalyzed_runs": 0,
      "few": false
     },
     {
      "runs": 37,
      "batches": 4,
      "seconds": 8393.562562988276,
      "divine": 97.25,
      "chaos": 583.5,
      "divine_per_hour": 41.7105367801485,
      "chaos_per_hour": 250.263220680891,
      "seconds_per_run": 226.8530422429264,
      "divine_per_run": 2.6283783783783785,
      "chaos_per_run": 15.77027027027027,
      "label": "모의 서판 나",
      "batch_ids": [
       4,
       5,
       8,
       15
      ],
      "batch_names": [
       null,
       null,
       null,
       null
      ],
      "unanalyzed_runs": 3,
      "few": false
     },
     {
      "runs": 29,
      "batches": 3,
      "seconds": 7033.725642447082,
      "divine": 86.33200000000001,
      "chaos": 517.9920000000001,
      "divine_per_hour": 44.18642634060322,
      "chaos_per_hour": 265.1185580436193,
      "seconds_per_run": 242.54226353265798,
      "divine_per_run": 2.9769655172413794,
      "chaos_per_run": 17.861793103448278,
      "label": "(서판 없음)",
      "batch_ids": [
       2,
       9,
       19
      ],
      "batch_names": [
       null,
       null,
       null
      ],
      "unanalyzed_runs": 1,
      "few": true
     },
     {
      "runs": 19,
      "batches": 2,
      "seconds": 4535.396821253687,
      "divine": 60.288,
      "chaos": 361.728,
      "divine_per_hour": 47.853982474681466,
      "chaos_per_hour": 287.1238948480888,
      "seconds_per_run": 238.70509585545724,
      "divine_per_run": 3.173052631578947,
      "chaos_per_run": 19.038315789473685,
      "label": "모의 서판 가 + 모의 서판 가",
      "batch_ids": [
       12,
       13
      ],
      "batch_names": [
       null,
       null
      ],
      "unanalyzed_runs": 1,
      "few": true
     },
     {
      "runs": 20,
      "batches": 2,
      "seconds": 4587.409267192602,
      "divine": 58.745,
      "chaos": 352.47,
      "divine_per_hour": 46.10053031728354,
      "chaos_per_hour": 276.6031819037013,
      "seconds_per_run": 229.3704633596301,
      "divine_per_run": 2.9372499999999997,
      "chaos_per_run": 17.6235,
      "label": "모의 서판 가 + 모의 서판 가 + 모의 서판 다",
      "batch_ids": [
       3,
       24
      ],
      "batch_names": [
       null,
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 20,
      "batches": 2,
      "seconds": 4611.502447643406,
      "divine": 61.8885,
      "chaos": 371.331,
      "divine_per_hour": 48.31366838238494,
      "chaos_per_hour": 289.8820102943097,
      "seconds_per_run": 230.57512238217032,
      "divine_per_run": 3.094425,
      "chaos_per_run": 18.56655,
      "label": "모의 서판 나 + 모의 서판 다 + 모의 서판 다",
      "batch_ids": [
       6,
       18
      ],
      "batch_names": [
       null,
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2562.2011099345605,
      "divine": 31.4705,
      "chaos": 188.823,
      "divine_per_hour": 44.21737214956307,
      "chaos_per_hour": 265.30423289737837,
      "seconds_per_run": 256.22011099345605,
      "divine_per_run": 3.14705,
      "chaos_per_run": 18.8823,
      "label": "모의 서판 가",
      "batch_ids": [
       10
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2420.643299897149,
      "divine": 24.622,
      "chaos": 147.732,
      "divine_per_hour": 36.618034554602154,
      "chaos_per_hour": 219.70820732761294,
      "seconds_per_run": 242.0643299897149,
      "divine_per_run": 2.4622,
      "chaos_per_run": 14.7732,
      "label": "모의 서판 가 + 모의 서판 가 + 모의 서판 나",
      "batch_ids": [
       1
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 9,
      "batches": 1,
      "seconds": 2186.6606982007784,
      "divine": 28.1525,
      "chaos": 168.91500000000002,
      "divine_per_hour": 46.34875455684171,
      "chaos_per_hour": 278.0925273410503,
      "seconds_per_run": 242.9622998000865,
      "divine_per_run": 3.1280555555555556,
      "chaos_per_run": 18.768333333333334,
      "label": "모의 서판 가 + 모의 서판 나 + 모의 서판 다",
      "batch_ids": [
       23
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 1,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2169.0642356969647,
      "divine": 19.819000000000003,
      "chaos": 118.914,
      "divine_per_hour": 32.89363165267178,
      "chaos_per_hour": 197.36178991603066,
      "seconds_per_run": 216.90642356969647,
      "divine_per_run": 1.9819000000000002,
      "chaos_per_run": 11.8914,
      "label": "모의 서판 가 + 모의 서판 다 + 모의 서판 다",
      "batch_ids": [
       11
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2396.8320984123848,
      "divine": 36.145,
      "chaos": 216.87,
      "divine_per_hour": 54.28915946435726,
      "chaos_per_hour": 325.7349567861436,
      "seconds_per_run": 239.68320984123847,
      "divine_per_run": 3.6145000000000005,
      "chaos_per_run": 21.687,
      "label": "모의 서판 나 + 모의 서판 나",
      "batch_ids": [
       22
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2605.024940066786,
      "divine": 20.4975,
      "chaos": 122.985,
      "divine_per_hour": 28.326408267748945,
      "chaos_per_hour": 169.95844960649367,
      "seconds_per_run": 260.5024940066786,
      "divine_per_run": 2.04975,
      "chaos_per_run": 12.2985,
      "label": "모의 서판 다",
      "batch_ids": [
       21
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2333.245008256431,
      "divine": 23.0425,
      "chaos": 138.255,
      "divine_per_hour": 35.55263150953378,
      "chaos_per_hour": 213.3157890572027,
      "seconds_per_run": 233.3245008256431,
      "divine_per_run": 2.30425,
      "chaos_per_run": 13.8255,
      "label": "모의 서판 다 + 모의 서판 다",
      "batch_ids": [
       7
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     }
    ],
    "by_master": [
     {
      "runs": 78,
      "batches": 16,
      "seconds": 18540.012146676178,
      "divine": 259.249,
      "chaos": 1555.4940000000001,
      "divine_per_hour": 50.33957866998053,
      "chaos_per_hour": 302.0374720198832,
      "seconds_per_run": 237.69246341892534,
      "divine_per_run": 3.3237051282051286,
      "chaos_per_run": 19.942230769230772,
      "id": "jado",
      "few": false
     },
     {
      "runs": 77,
      "batches": 16,
      "seconds": 18647.587884324097,
      "divine": 232.135,
      "chaos": 1392.81,
      "divine_per_hour": 44.814696956195114,
      "chaos_per_hour": 268.88818173717067,
      "seconds_per_run": 242.1764660301831,
      "divine_per_run": 3.0147402597402597,
      "chaos_per_run": 18.08844155844156,
      "id": "doryani",
      "few": false
     },
     {
      "runs": 40,
      "batches": 8,
      "seconds": 9084.10012599057,
      "divine": 108.212,
      "chaos": 649.272,
      "divine_per_hour": 42.88407157528114,
      "chaos_per_hour": 257.3044294516869,
      "seconds_per_run": 227.10250314976423,
      "divine_per_run": 2.7053000000000003,
      "chaos_per_run": 16.2318,
      "id": "hilda",
      "few": false
     },
     {
      "runs": 39,
      "batches": 8,
      "seconds": 9295.117995911638,
      "divine": 92.89,
      "chaos": 557.34,
      "divine_per_hour": 35.976304996567464,
      "chaos_per_hour": 215.85782997940478,
      "seconds_per_run": 238.3363588695292,
      "divine_per_run": 2.3817948717948716,
      "chaos_per_run": 14.290769230769232,
      "id": null,
      "few": false
     }
    ],
    "league": "Standard",
    "prices": {
     "state": "fresh",
     "source": "poe.ninja",
     "from": "2026-12-10 12:00:00",
     "to": "2026-12-10 12:00:00",
     "stale_categories": [],
     "missing_categories": [],
     "error": null,
     "min_unit_divine": 0
    }
   }
  }
 },
 "unpriced": {
  "generated_at": "모의 데이터",
  "settings": {
   "min_runs": 10,
   "min_batches": {
    "tablet": 4,
    "waystone": 2
   },
   "bootstrap_unit": "batch",
   "bootstrap_reps": 400,
   "bootstrap_cap": 100,
   "seed": 20261210,
   "level": 0.95
  },
  "masters": [
   {
    "id": "doryani",
    "name": "도리아니"
   },
   {
    "id": "jado",
    "name": "자도"
   },
   {
    "id": "hilda",
    "name": "힐다"
   }
  ],
  "leagues": {
   "Standard": {
    "priced": false,
    "unanalyzed_runs": 6,
    "all": {
     "runs": 234,
     "batches": 24,
     "seconds": 55566.81815290248,
     "divine": null,
     "chaos": null,
     "divine_per_hour": null,
     "chaos_per_hour": null,
     "seconds_per_run": 237.4650348414636,
     "divine_per_run": null,
     "chaos_per_run": null
    },
    "waystone_registered": {
     "runs": 165,
     "batches": 24,
     "seconds": 38730.45841204235,
     "divine": null,
     "chaos": null,
     "divine_per_hour": null,
     "chaos_per_hour": null,
     "seconds_per_run": 234.73005098207486,
     "divine_per_run": null,
     "chaos_per_run": null
    },
    "options": [
     {
      "id": 6,
      "kind": "tablet",
      "label": "모의 옵션 가: 몬스터 수 #% 증가",
      "template": "모의 옵션 가: 몬스터 수 #% 증가",
      "ranges": [
       [
        11,
        20
       ]
      ],
      "with": {
       "runs": 98,
       "batches": 10,
       "seconds": 23484.2460422087,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 239.63516369600714,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 136,
       "batches": 14,
       "seconds": 32082.57211069378,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 235.90126551980723,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": 3.733898176199915,
       "ratio": 1.015828224439459,
       "interval": [
        -9.50243170869689,
        15.506680785824278
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 4,
      "kind": "tablet",
      "label": "모의 옵션 나: 아이템 수량 #% 증가",
      "template": "모의 옵션 나: 아이템 수량 #% 증가",
      "ranges": [
       [
        6,
        12
       ]
      ],
      "with": {
       "runs": 127,
       "batches": 13,
       "seconds": 29735.724706641773,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 234.13956461922655,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 107,
       "batches": 11,
       "seconds": 25831.093446260707,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 241.41208828281034,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -7.272523663583797,
       "ratio": 0.9698750641887321,
       "interval": [
        -18.851982742299743,
        5.7681061183589
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 2,
      "kind": "tablet",
      "label": "모의 옵션 다: 몬스터 피해 #% 증가",
      "template": "모의 옵션 다: 몬스터 피해 #% 증가",
      "ranges": [
       [
        15,
        30
       ]
      ],
      "with": {
       "runs": 116,
       "batches": 12,
       "seconds": 27135.798184935495,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 233.92929469771977,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 118,
       "batches": 12,
       "seconds": 28431.019967966986,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 240.9408471861609,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -7.01155248844114,
       "ratio": 0.9708992785145155,
       "interval": [
        -18.961245980490414,
        4.945075058646174
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 7,
      "kind": "tablet",
      "label": "모의 옵션 라: 모의 상자에서 #~#개 추가로 나옴",
      "template": "모의 옵션 라: 모의 상자에서 #~#개 추가로 나옴",
      "ranges": [
       [
        1,
        2
       ],
       [
        3,
        5
       ]
      ],
      "with": {
       "runs": 80,
       "batches": 8,
       "seconds": 18928.887359798435,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 236.61109199748043,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 154,
       "batches": 16,
       "seconds": 36637.930793104046,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 237.90864151366264,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -1.2975495161822153,
       "ratio": 0.9945460177153435,
       "interval": [
        -14.08869855866591,
        10.722533805654425
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 1,
      "kind": "tablet",
      "label": "모의 옵션 마: 정예 몬스터 #% 증가",
      "template": "모의 옵션 마: 정예 몬스터 #% 증가",
      "ranges": [
       [
        9,
        16
       ]
      ],
      "with": {
       "runs": 79,
       "batches": 8,
       "seconds": 18559.517623850148,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 234.93060283354617,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 155,
       "batches": 16,
       "seconds": 37007.30052905233,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 238.75677760678923,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -3.8261747732430536,
       "ratio": 0.9839745920028105,
       "interval": [
        -14.805923656555738,
        6.742491509639361
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 5,
      "kind": "tablet",
      "label": "모의 옵션 바: 이동 속도 #% 감소",
      "template": "모의 옵션 바: 이동 속도 #% 감소",
      "ranges": [
       [
        6,
        10
       ]
      ],
      "with": {
       "runs": 118,
       "batches": 12,
       "seconds": 28175.21584080963,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 238.7730156000816,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 116,
       "batches": 12,
       "seconds": 27391.60231209285,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 236.1345026904556,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": 2.6385129096260016,
       "ratio": 1.01117377121752,
       "interval": [
        -7.721196707363847,
        15.132930056211947
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 3,
      "kind": "tablet_type",
      "label": "모의 서판 가",
      "template": "모의 서판 종류 가: 지도에 모의 상자 #개 추가",
      "ranges": [],
      "with": {
       "runs": 118,
       "batches": 12,
       "seconds": 28192.925453088115,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 238.92309706006878,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 116,
       "batches": 12,
       "seconds": 27373.892699814365,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 235.98183361908934,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": 2.9412634409794407,
       "ratio": 1.0124639401087419,
       "interval": [
        -10.637012411014249,
        13.584041595200638
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 0,
      "kind": "tablet_type",
      "label": "모의 서판 나",
      "template": "모의 서판 종류 나: 지도에 모의 제단 #개 추가",
      "ranges": [],
      "with": {
       "runs": 126,
       "batches": 13,
       "seconds": 29740.751128054366,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 236.03770736551084,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 108,
       "batches": 11,
       "seconds": 25826.067024848115,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 239.13025023007515,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -3.092542864564308,
       "ratio": 0.9870675380400896,
       "interval": [
        -15.386808202599331,
        9.51703520378937
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 8,
      "kind": "tablet_type",
      "label": "모의 서판 다",
      "template": "모의 서판 종류 다: 지도에 모의 균열 #개 추가",
      "ranges": [],
      "with": {
       "runs": 79,
       "batches": 8,
       "seconds": 18492.906597056968,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 234.08742527920214,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 155,
       "batches": 16,
       "seconds": 37073.911555845516,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 239.18652616674527,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -5.0991008875431305,
       "ratio": 0.9786814877524147,
       "interval": [
        -17.197122356006016,
        7.0273303023406655
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 11,
      "kind": "waystone",
      "label": "모의 경로석 옵션 가: 몬스터 무리 규모 #% 증가",
      "template": "모의 경로석 옵션 가: 몬스터 무리 규모 #% 증가",
      "ranges": [
       [
        10,
        30
       ]
      ],
      "with": {
       "runs": 102,
       "batches": 24,
       "seconds": 23912.59636312437,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 234.43721924631734,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 63,
       "batches": 23,
       "seconds": 14817.862048917983,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 235.20415950663465,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -0.7669402603173125,
       "ratio": 0.9967392572396422,
       "interval": [
        -14.456490195775501,
        15.284076336746454
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 13,
      "kind": "waystone",
      "label": "모의 경로석 옵션 나: 희귀 몬스터 #% 증가",
      "template": "모의 경로석 옵션 나: 희귀 몬스터 #% 증가",
      "ranges": [
       [
        20,
        40
       ]
      ],
      "with": {
       "runs": 89,
       "batches": 23,
       "seconds": 20855.230486858032,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 234.3284324366071,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 76,
       "batches": 24,
       "seconds": 17875.22792518432,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 235.20036743663582,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -0.8719350000287136,
       "ratio": 0.9962927991587275,
       "interval": [
        -14.397688651968267,
        11.97093298751328
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 10,
      "kind": "waystone",
      "label": "모의 경로석 옵션 다: 몬스터 생명력 #% 증가",
      "template": "모의 경로석 옵션 다: 몬스터 생명력 #% 증가",
      "ranges": [
       [
        20,
        40
       ]
      ],
      "with": {
       "runs": 90,
       "batches": 24,
       "seconds": 20211.67904558313,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 224.57421161759032,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 75,
       "batches": 24,
       "seconds": 18518.779366459225,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 246.91705821945632,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": -22.342846601866,
       "ratio": 0.9095127458467936,
       "interval": [
        -40.59716606000723,
        -2.992459425092484
       ],
       "clear": true
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 9,
      "kind": "waystone",
      "label": "모의 경로석 옵션 라: 플레이어 회복 #% 감소",
      "template": "모의 경로석 옵션 라: 플레이어 회복 #% 감소",
      "ranges": [
       [
        20,
        48
       ]
      ],
      "with": {
       "runs": 102,
       "batches": 24,
       "seconds": 24200.3363149838,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 237.25819916650784,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 63,
       "batches": 24,
       "seconds": 14530.122097058551,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 230.63685868346906,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": 6.621340483038779,
       "ratio": 1.0287089432315155,
       "interval": [
        -13.582824305084621,
        24.435920311758373
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     },
     {
      "id": 12,
      "kind": "waystone",
      "label": "모의 경로석 옵션 마: 몬스터가 #% 확률로 추가 투사체",
      "template": "모의 경로석 옵션 마: 몬스터가 #% 확률로 추가 투사체",
      "ranges": [
       [
        10,
        20
       ]
      ],
      "with": {
       "runs": 106,
       "batches": 24,
       "seconds": 24914.80404335093,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 235.04532116368802,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "without": {
       "runs": 59,
       "batches": 22,
       "seconds": 13815.654368691421,
       "divine": null,
       "chaos": null,
       "divine_per_hour": null,
       "chaos_per_hour": null,
       "seconds_per_run": 234.16363336765122,
       "divine_per_run": null,
       "chaos_per_run": null
      },
      "diff": null,
      "ratio": null,
      "interval": null,
      "clear": false,
      "few": false,
      "top_excluded": null,
      "per_run_seconds": {
       "diff": 0.8816877960368004,
       "ratio": 1.0037652635610266,
       "interval": [
        -9.542080856066043,
        13.384782439913703
       ],
       "clear": false
      },
      "per_run_divine": {
       "diff": null,
       "ratio": null,
       "interval": null,
       "clear": false
      }
     }
    ],
    "combos": [
     {
      "runs": 40,
      "batches": 4,
      "seconds": 9731.550020912373,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 243.28875052280932,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 가 + 모의 서판 나",
      "batch_ids": [
       14,
       16,
       17,
       20
      ],
      "batch_names": [
       null,
       null,
       null,
       null
      ],
      "unanalyzed_runs": 0,
      "few": false
     },
     {
      "runs": 37,
      "batches": 4,
      "seconds": 8393.562562988276,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 226.8530422429264,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 나",
      "batch_ids": [
       4,
       5,
       8,
       15
      ],
      "batch_names": [
       null,
       null,
       null,
       null
      ],
      "unanalyzed_runs": 3,
      "few": false
     },
     {
      "runs": 29,
      "batches": 3,
      "seconds": 7033.725642447082,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 242.54226353265798,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "(서판 없음)",
      "batch_ids": [
       2,
       9,
       19
      ],
      "batch_names": [
       null,
       null,
       null
      ],
      "unanalyzed_runs": 1,
      "few": true
     },
     {
      "runs": 19,
      "batches": 2,
      "seconds": 4535.396821253687,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 238.70509585545724,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 가 + 모의 서판 가",
      "batch_ids": [
       12,
       13
      ],
      "batch_names": [
       null,
       null
      ],
      "unanalyzed_runs": 1,
      "few": true
     },
     {
      "runs": 20,
      "batches": 2,
      "seconds": 4587.409267192602,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 229.3704633596301,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 가 + 모의 서판 가 + 모의 서판 다",
      "batch_ids": [
       3,
       24
      ],
      "batch_names": [
       null,
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 20,
      "batches": 2,
      "seconds": 4611.502447643406,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 230.57512238217032,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 나 + 모의 서판 다 + 모의 서판 다",
      "batch_ids": [
       6,
       18
      ],
      "batch_names": [
       null,
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2562.2011099345605,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 256.22011099345605,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 가",
      "batch_ids": [
       10
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2420.643299897149,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 242.0643299897149,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 가 + 모의 서판 가 + 모의 서판 나",
      "batch_ids": [
       1
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 9,
      "batches": 1,
      "seconds": 2186.6606982007784,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 242.9622998000865,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 가 + 모의 서판 나 + 모의 서판 다",
      "batch_ids": [
       23
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 1,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2169.0642356969647,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 216.90642356969647,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 가 + 모의 서판 다 + 모의 서판 다",
      "batch_ids": [
       11
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2396.8320984123848,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 239.68320984123847,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 나 + 모의 서판 나",
      "batch_ids": [
       22
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2605.024940066786,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 260.5024940066786,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 다",
      "batch_ids": [
       21
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     },
     {
      "runs": 10,
      "batches": 1,
      "seconds": 2333.245008256431,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 233.3245008256431,
      "divine_per_run": null,
      "chaos_per_run": null,
      "label": "모의 서판 다 + 모의 서판 다",
      "batch_ids": [
       7
      ],
      "batch_names": [
       null
      ],
      "unanalyzed_runs": 0,
      "few": true
     }
    ],
    "by_master": [
     {
      "runs": 78,
      "batches": 16,
      "seconds": 18540.012146676178,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 237.69246341892534,
      "divine_per_run": null,
      "chaos_per_run": null,
      "id": "jado",
      "few": false
     },
     {
      "runs": 77,
      "batches": 16,
      "seconds": 18647.587884324097,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 242.1764660301831,
      "divine_per_run": null,
      "chaos_per_run": null,
      "id": "doryani",
      "few": false
     },
     {
      "runs": 40,
      "batches": 8,
      "seconds": 9084.10012599057,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 227.10250314976423,
      "divine_per_run": null,
      "chaos_per_run": null,
      "id": "hilda",
      "few": false
     },
     {
      "runs": 39,
      "batches": 8,
      "seconds": 9295.117995911638,
      "divine": null,
      "chaos": null,
      "divine_per_hour": null,
      "chaos_per_hour": null,
      "seconds_per_run": 238.3363588695292,
      "divine_per_run": null,
      "chaos_per_run": null,
      "id": null,
      "few": false
     }
    ],
    "league": "Standard",
    "prices": {
     "state": "none",
     "source": "poe.ninja",
     "from": null,
     "to": null,
     "stale_categories": [],
     "missing_categories": [],
     "error": null,
     "min_unit_divine": 0
    }
   }
  }
 }
};
