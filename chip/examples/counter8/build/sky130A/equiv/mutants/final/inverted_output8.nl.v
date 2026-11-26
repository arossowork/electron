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
 wire net3;
 wire net4;
 wire net5;
 wire net6;
 wire net7;
 wire net8;
 wire net9;
 wire net10;
 wire net1;
 wire net2;
 wire clknet_0_clk;
 wire clknet_1_0__leaf_clk;
 wire clknet_1_1__leaf_clk;
 wire net11;
 wire net12;
 wire net13;
 wire net14;
 wire net15;

 sky130_fd_sc_hd__decap_3 FILLER_0_3 ();
 sky130_fd_sc_hd__decap_4 FILLER_0_49 ();
 sky130_fd_sc_hd__fill_1 FILLER_1_30 ();
 sky130_fd_sc_hd__fill_1 FILLER_1_52 ();
 sky130_fd_sc_hd__fill_1 FILLER_2_15 ();
 sky130_fd_sc_hd__fill_2 FILLER_2_47 ();
 sky130_fd_sc_hd__fill_2 FILLER_3_7 ();
 sky130_fd_sc_hd__decap_4 FILLER_4_19 ();
 sky130_fd_sc_hd__fill_1 FILLER_4_27 ();
 sky130_fd_sc_hd__fill_2 FILLER_4_3 ();
 sky130_fd_sc_hd__decap_3 FILLER_5_42 ();
 sky130_fd_sc_hd__fill_1 FILLER_6_20 ();
 sky130_fd_sc_hd__fill_1 FILLER_6_29 ();
 sky130_fd_sc_hd__fill_2 FILLER_6_7 ();
 sky130_fd_sc_hd__fill_2 FILLER_7_47 ();
 sky130_fd_sc_hd__fill_2 FILLER_8_26 ();
 sky130_fd_sc_hd__fill_2 FILLER_8_7 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_0_Left_9 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_0_Right_0 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_1_Left_10 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_1_Right_1 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_2_Left_11 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_2_Right_2 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_3_Left_12 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_3_Right_3 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_4_Left_13 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_4_Right_4 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_5_Left_14 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_5_Right_5 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_6_Left_15 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_6_Right_6 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_7_Left_16 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_7_Right_7 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_8_Left_17 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_8_Right_8 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_0_18 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_2_19 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_4_20 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_6_21 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_8_22 ();
 sky130_fd_sc_hd__xnor2_1 _27_ (.A(net3),
    .B(net1),
    .Y(_08_));
 sky130_fd_sc_hd__nor2_1 _28_ (.A(net2),
    .B(_08_),
    .Y(_07_));
 sky130_fd_sc_hd__nand2_1 _29_ (.A(net6),
    .B(net7),
    .Y(_15_));
 sky130_fd_sc_hd__o21ai_0 _30_ (.A1(_09_),
    .A2(_15_),
    .B1(net13),
    .Y(_16_));
 sky130_fd_sc_hd__or3_1 _31_ (.A(net8),
    .B(_09_),
    .C(_15_),
    .X(_17_));
 sky130_fd_sc_hd__a21oi_2 _32_ (.A1(_16_),
    .A2(_17_),
    .B1(net2),
    .Y(_04_));
 sky130_fd_sc_hd__nand3_1 _33_ (.A(net6),
    .B(net7),
    .C(net8),
    .Y(_18_));
 sky130_fd_sc_hd__o21ai_0 _34_ (.A1(_09_),
    .A2(_18_),
    .B1(net12),
    .Y(_19_));
 sky130_fd_sc_hd__or3_1 _35_ (.A(net12),
    .B(_09_),
    .C(_18_),
    .X(_20_));
 sky130_fd_sc_hd__a21oi_2 _36_ (.A1(_19_),
    .A2(_20_),
    .B1(net2),
    .Y(_03_));
 sky130_fd_sc_hd__inv_1 _37_ (.A(net6),
    .Y(_21_));
 sky130_fd_sc_hd__xnor2_1 _38_ (.A(_21_),
    .B(_09_),
    .Y(_22_));
 sky130_fd_sc_hd__nand4_4 _39_ (.A(net4),
    .B(net3),
    .C(net5),
    .D(net1),
    .Y(_09_));
 sky130_fd_sc_hd__nor2_1 _40_ (.A(net2),
    .B(_22_),
    .Y(_02_));
 sky130_fd_sc_hd__o21ai_0 _41_ (.A1(_21_),
    .A2(_09_),
    .B1(net14),
    .Y(_23_));
 sky130_fd_sc_hd__or3_1 _42_ (.A(_21_),
    .B(net7),
    .C(_09_),
    .X(_24_));
 sky130_fd_sc_hd__a21oi_2 _43_ (.A1(_23_),
    .A2(_24_),
    .B1(net2),
    .Y(_01_));
 sky130_fd_sc_hd__nand2_1 _44_ (.A(net3),
    .B(net1),
    .Y(_25_));
 sky130_fd_sc_hd__xor2_1 _45_ (.A(net4),
    .B(_25_),
    .X(_26_));
 sky130_fd_sc_hd__nor2_1 _46_ (.A(net2),
    .B(_26_),
    .Y(_00_));
 sky130_fd_sc_hd__nand4_1 _47_ (.A(net6),
    .B(net7),
    .C(net8),
    .D(net9),
    .Y(_10_));
 sky130_fd_sc_hd__o21ai_0 _48_ (.A1(_09_),
    .A2(_10_),
    .B1(net11),
    .Y(_11_));
 sky130_fd_sc_hd__or3_1 _49_ (.A(net11),
    .B(_09_),
    .C(_10_),
    .X(_12_));
 sky130_fd_sc_hd__a21oi_2 _50_ (.A1(_11_),
    .A2(_12_),
    .B1(net2),
    .Y(_06_));
 sky130_fd_sc_hd__nand3_1 _51_ (.A(net4),
    .B(net3),
    .C(net1),
    .Y(_13_));
 sky130_fd_sc_hd__xor2_1 _52_ (.A(net15),
    .B(_13_),
    .X(_14_));
 sky130_fd_sc_hd__nor2_1 _53_ (.A(net2),
    .B(_14_),
    .Y(_05_));
 sky130_fd_sc_hd__dfxtp_1 _54_ (.CLK(clknet_1_1__leaf_clk),
    .D(_07_),
    .Q(net3));
 sky130_fd_sc_hd__dfxtp_1 _55_ (.CLK(clknet_1_1__leaf_clk),
    .D(_00_),
    .Q(net4));
 sky130_fd_sc_hd__dfxtp_1 _56_ (.CLK(clknet_1_1__leaf_clk),
    .D(_05_),
    .Q(net5));
 sky130_fd_sc_hd__dfxtp_1 _57_ (.CLK(clknet_1_0__leaf_clk),
    .D(_02_),
    .Q(net6));
 sky130_fd_sc_hd__dfxtp_1 _58_ (.CLK(clknet_1_0__leaf_clk),
    .D(_01_),
    .Q(net7));
 sky130_fd_sc_hd__dfxtp_1 _59_ (.CLK(clknet_1_0__leaf_clk),
    .D(_04_),
    .Q(net8));
 sky130_fd_sc_hd__dfxtp_1 _60_ (.CLK(clknet_1_0__leaf_clk),
    .D(_03_),
    .Q(net9));
 sky130_fd_sc_hd__dfxtp_1 _61_ (.CLK(clknet_1_1__leaf_clk),
    .D(_06_),
    .Q(net10));
 sky130_fd_sc_hd__clkbuf_16 clkbuf_0_clk (.A(clk),
    .X(clknet_0_clk));
 sky130_fd_sc_hd__clkbuf_16 clkbuf_1_0__f_clk (.A(clknet_0_clk),
    .X(clknet_1_0__leaf_clk));
 sky130_fd_sc_hd__clkbuf_16 clkbuf_1_1__f_clk (.A(clknet_0_clk),
    .X(clknet_1_1__leaf_clk));
 sky130_fd_sc_hd__dlygate4sd3_1 hold11 (.A(net10),
    .X(net11));
 sky130_fd_sc_hd__dlygate4sd3_1 hold12 (.A(net9),
    .X(net12));
 sky130_fd_sc_hd__dlygate4sd3_1 hold13 (.A(net8),
    .X(net13));
 sky130_fd_sc_hd__dlygate4sd3_1 hold14 (.A(net7),
    .X(net14));
 sky130_fd_sc_hd__dlygate4sd3_1 hold15 (.A(net5),
    .X(net15));
 sky130_fd_sc_hd__buf_2 input1 (.A(en),
    .X(net1));
 sky130_fd_sc_hd__buf_2 input2 (.A(rst),
    .X(net2));
 sky130_fd_sc_hd__buf_2 output10 (.A(net10),
    .X(count[7]));
 sky130_fd_sc_hd__buf_2 output3 (.A(net3),
    .X(count[0]));
 sky130_fd_sc_hd__buf_2 output4 (.A(net4),
    .X(count[1]));
 sky130_fd_sc_hd__buf_2 output5 (.A(net5),
    .X(count[2]));
 sky130_fd_sc_hd__buf_2 output6 (.A(net6),
    .X(count[3]));
 sky130_fd_sc_hd__buf_2 output7 (.A(net7),
    .X(count[4]));
 sky130_fd_sc_hd__buf_2 output8 (.A(net8),
    .X(mut_inv_output8));
 sky130_fd_sc_hd__buf_2 output9 (.A(net9),
    .X(count[6]));
  wire mut_inv_output8;
  assign count[5]= ~mut_inv_output8;
endmodule
