module counter8 (clk,
    en,
    rst,
    count);
 input clk;
 input en;
 input rst;
 output [7:0] count;

 wire _00_;
 wire _01_;
 wire _02_;
 wire _03_;
 wire _04_;
 wire _05_;
 wire _06_;
 wire _07_;
 wire _08_;
 wire _09_;
 wire _10_;
 wire _11_;
 wire _12_;
 wire _13_;
 wire _14_;
 wire _15_;
 wire _16_;
 wire _17_;
 wire _18_;
 wire _19_;
 wire _20_;
 wire _21_;
 wire _22_;
 wire _23_;
 wire _24_;
 wire _25_;
 wire _26_;
 wire _27_;
 wire net2;
 wire net3;
 wire net4;
 wire net5;
 wire net6;
 wire net7;
 wire net8;
 wire net9;
 wire net1;
 wire clknet_0_clk;
 wire clknet_1_0__leaf_clk;
 wire clknet_1_1__leaf_clk;

 gf180mcu_fd_sc_mcu7t5v0__fillcap_32 FILLER_0_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_0_36 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_0_44 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_0_51 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_0_59 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_0_88 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_0_90 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_10_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_10_37 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_10_41 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_10_43 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_11_12 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_16 FILLER_11_72 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_11_8 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_11_88 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_11_90 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_12_10 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_12_14 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_12_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_12_23 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_12_31 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_12_33 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_12_36 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_12_38 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_16 FILLER_12_70 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_12_86 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_12_90 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_1_18 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_16 FILLER_1_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_1_90 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_2_10 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_2_14 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_2_16 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_2_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_2_87 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_3_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_3_6 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_3_8 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_3_84 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_4_10 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_4_14 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_4_16 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_4_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_4_37 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_4_60 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_5_10 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_5_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_5_30 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_5_38 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_5_40 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_5_72 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_5_80 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_5_84 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_6_10 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_8 FILLER_6_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_6_22 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_6_87 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_7_10 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_7_35 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_7_44 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_16 FILLER_7_72 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_7_8 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_7_88 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_7_90 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_8_37 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_9_2 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_9_41 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_9_45 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_9_63 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_2 FILLER_9_67 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_9_69 ();
 gf180mcu_fd_sc_mcu7t5v0__fill_1 FILLER_9_72 ();
 gf180mcu_fd_sc_mcu7t5v0__fillcap_4 FILLER_9_81 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_0_Left_13 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_0_Right_0 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_10_Left_23 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_10_Right_10 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_11_Left_24 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_11_Right_11 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_12_Left_25 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_12_Right_12 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_1_Left_14 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_1_Right_1 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_2_Left_15 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_2_Right_2 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_3_Left_16 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_3_Right_3 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_4_Left_17 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_4_Right_4 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_5_Left_18 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_5_Right_5 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_6_Left_19 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_6_Right_6 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_7_Left_20 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_7_Right_7 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_8_Left_21 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_8_Right_8 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_9_Left_22 ();
 gf180mcu_fd_sc_mcu7t5v0__endcap PHY_EDGE_ROW_9_Right_9 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_0_26 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_0_27 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_10_37 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_11_38 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_12_39 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_12_40 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_1_28 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_2_29 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_3_30 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_4_31 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_5_32 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_6_33 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_7_34 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_8_35 ();
 gf180mcu_fd_sc_mcu7t5v0__filltie TAP_TAPCELL_ROW_9_36 ();
 gf180mcu_fd_sc_mcu7t5v0__buf_2 _28_ (.I(rst),
    .Z(_08_));
 gf180mcu_fd_sc_mcu7t5v0__xnor2_4 _29_ (.A1(net2),
    .A2(net1),
    .ZN(_09_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_4 _30_ (.A1(_08_),
    .A2(_15_),
    .ZN(_05_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _31_ (.A1(net5),
    .A2(net6),
    .ZN(_16_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _32_ (.A1(_10_),
    .A2(_16_),
    .B(net7),
    .ZN(_17_));
 gf180mcu_fd_sc_mcu7t5v0__or3_2 _33_ (.A1(net7),
    .A2(_10_),
    .A3(_16_),
    .Z(_18_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_4 _34_ (.A1(_17_),
    .A2(_18_),
    .B(_08_),
    .ZN(_04_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _35_ (.A1(net5),
    .A2(net6),
    .A3(net7),
    .ZN(_19_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _36_ (.A1(_10_),
    .A2(_19_),
    .B(net8),
    .ZN(_20_));
 gf180mcu_fd_sc_mcu7t5v0__or3_2 _37_ (.A1(net8),
    .A2(_10_),
    .A3(_19_),
    .Z(_21_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_4 _38_ (.A1(_20_),
    .A2(_21_),
    .B(_08_),
    .ZN(_03_));
 gf180mcu_fd_sc_mcu7t5v0__xor2_2 _39_ (.A1(net5),
    .A2(_10_),
    .Z(_22_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_4 _40_ (.A1(_08_),
    .A2(_09_),
    .ZN(_07_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_4 _41_ (.A1(_08_),
    .A2(_22_),
    .ZN(_02_));
 gf180mcu_fd_sc_mcu7t5v0__clkinv_1 _42_ (.I(net5),
    .ZN(_23_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _43_ (.A1(_23_),
    .A2(_10_),
    .B(net6),
    .ZN(_24_));
 gf180mcu_fd_sc_mcu7t5v0__or3_2 _44_ (.A1(_23_),
    .A2(net6),
    .A3(_10_),
    .Z(_25_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_4 _45_ (.A1(_24_),
    .A2(_25_),
    .B(_08_),
    .ZN(_01_));
 gf180mcu_fd_sc_mcu7t5v0__nand2_1 _46_ (.A1(net2),
    .A2(net1),
    .ZN(_26_));
 gf180mcu_fd_sc_mcu7t5v0__xor2_1 _47_ (.A1(net3),
    .A2(_26_),
    .Z(_27_));
 gf180mcu_fd_sc_mcu7t5v0__nor2_4 _48_ (.A1(_08_),
    .A2(_27_),
    .ZN(_00_));
 gf180mcu_fd_sc_mcu7t5v0__nand4_4 _49_ (.A1(net3),
    .A2(net2),
    .A3(net4),
    .A4(net1),
    .ZN(_10_));
 gf180mcu_fd_sc_mcu7t5v0__nand4_1 _50_ (.A1(net5),
    .A2(net6),
    .A3(net7),
    .A4(net8),
    .ZN(_11_));
 gf180mcu_fd_sc_mcu7t5v0__oai21_1 _51_ (.A1(_10_),
    .A2(_11_),
    .B(net9),
    .ZN(_12_));
 gf180mcu_fd_sc_mcu7t5v0__or3_2 _52_ (.A1(net9),
    .A2(_10_),
    .A3(_11_),
    .Z(_13_));
 gf180mcu_fd_sc_mcu7t5v0__aoi21_4 _53_ (.A1(_12_),
    .A2(_13_),
    .B(_08_),
    .ZN(_06_));
 gf180mcu_fd_sc_mcu7t5v0__nand3_1 _54_ (.A1(net3),
    .A2(net2),
    .A3(net1),
    .ZN(_14_));
 gf180mcu_fd_sc_mcu7t5v0__xor2_1 _55_ (.A1(net4),
    .A2(_14_),
    .Z(_15_));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _56_ (.D(_07_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(net2));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _57_ (.D(_00_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(net3));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _58_ (.D(_05_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(net4));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _59_ (.D(_02_),
    .CLK(clknet_1_0__leaf_clk),
    .Q(net5));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _60_ (.D(_01_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(net6));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _61_ (.D(_04_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(net7));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _62_ (.D(_03_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(net8));
 gf180mcu_fd_sc_mcu7t5v0__dffq_1 _63_ (.D(_06_),
    .CLK(clknet_1_1__leaf_clk),
    .Q(net9));
 gf180mcu_fd_sc_mcu7t5v0__clkbuf_16 clkbuf_0_clk (.I(clk),
    .Z(clknet_0_clk));
 gf180mcu_fd_sc_mcu7t5v0__clkbuf_16 clkbuf_1_0__f_clk (.I(clknet_0_clk),
    .Z(clknet_1_0__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__clkbuf_16 clkbuf_1_1__f_clk (.I(clknet_0_clk),
    .Z(clknet_1_1__leaf_clk));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 input1 (.I(en),
    .Z(net1));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 output2 (.I(net2),
    .Z(count[0]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 output3 (.I(net3),
    .Z(count[1]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 output4 (.I(net4),
    .Z(count[2]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 output5 (.I(net5),
    .Z(count[3]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 output6 (.I(net6),
    .Z(count[4]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 output7 (.I(net7),
    .Z(count[5]));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 output8 (.I(net8),
    .Z(mut_inv_output8));
 gf180mcu_fd_sc_mcu7t5v0__buf_1 output9 (.I(net9),
    .Z(count[7]));
  wire mut_inv_output8;
  assign count[6]= ~mut_inv_output8;
endmodule
