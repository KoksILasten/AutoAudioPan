(
~audioDevice = " WASAPI : Speakers (RME MADIface USB)";
~microphone = "WASAPI : Desktop Microphone (Wireless GO II RX)";
~soundSourcePath = "music.mp3";
~roomRadiusMeters = 7.4;

~angles7 = [45, -45, 0, 90, -90, 135, -135];
~angles5 = [45, -45, 0, 90, -90];
~angles3 = [45, -45, 0];

~activeSpeakerLayout = ~angles7;
ServerOptions.outDevices.postln;
ServerOptions.devices.do({ |dev| dev.postln });
ServerOptions.inDevices.postln;

s.options.outDevice_(~audioDevice);
s.options.inDevice_(~microphone);

s.options.numOutputBusChannels_(8);
s.options.numInputBusChannels_(1);

Server.default.options.blockSize = 64;
Server.default.options.hardwareBufferSize = 64;
s.meter;
s.latency = 0.02;

s.waitForBoot({
	"Server booted! Loading buffer...".postln;
	~domebus = Bus.audio(s, 8);
	~testTrack = Buffer.read(s, thisProcess.nowExecutingPath.dirname +/+ ~soundSourcePath, action: {
		{
			"Buffer loaded!".postln;

			~angles7 = [45, -45, 0, 90, -90, 135, -135];
		~angles5 = [45, -45, 0, 90, -90];
		~angles3 = [45, -45, 0];

		~numSpeakers = ~activeSpeakerLayout.size;

		~angles = ~activeSpeakerLayout;

		~spkrCoords = ~angles.collect{ |deg|
			var rad = deg.degrad;
			[sin(rad).neg, cos(rad)];
		};

		~sortedIndices = ~angles.order;

		~pairs = Array.fill(~numSpeakers, {|i|
			var idx1 = ~sortedIndices[i];
			var idx2 = ~sortedIndices[(i+1) % ~numSpeakers];
			[idx1,idx2]
		});

		~invMatrices = ~pairs.collect{|pair|
			var spkr1 = ~spkrCoords[pair[0]];
			var spkr2 = ~spkrCoords[pair[1]];
			var x1 = spkr1[0], y1 = spkr1[1];
			var x2 = spkr2[0], y2 = spkr2[1];

			var det = (x1 * y2) - (x2 * y1);

			var epsilon = 0.0001;
			if(det.abs < epsilon) { Error("Invalid speaker layout: Speakers are co-linear.").throw};

			[
				[y2/det, x2.neg / det],
				[y1.neg/det, x1 / det]
			]
		};

		~flatInvMatrices = ~invMatrices.flat;
		~flatSpkrCoords = ~spkrCoords.flat;

		SynthDef(\HybridPanner, {
			|out=0, in=0, bufnum=0, roomRadiusMeters=7.4, targetX =0, targetY=1, hybridWeight=0.5, dbapBlur =0.2, dbapRolloff=4, lfeLevel=0, vbapSpread=0.0, masterGain=1.0|

			var insig = SoundIn.ar(0) * 0.8;
			var sig = Mix.new(insig) * Lag.kr(masterGain, 0.02);

			var srcX = Lag.kr(targetX, 0.02);
			var srcY = Lag.kr(targetY, 0.02);
			var spread = Lag.kr(vbapSpread, 0.05);

			var azimuth = atan2(srcX.neg, srcY);
			var sideAmount = (azimuth.abs / (pi/2)).clip(0.0, 1.0);
			var sidePull = spread * sideAmount;
			var biasedX = (srcX + (srcX.sign * sidePull)).clip(-1.0, 1.0);
			var biasedY = srcY;

			var normDist = ~numSpeakers.collect{|i|
				var spkrX = ~flatSpkrCoords[i*2];
		        var spkrY = ~flatSpkrCoords[(i*2)+1];

				sqrt((biasedX - spkrX).squared + (biasedY - spkrY).squared);
			};

			var dbapA = dbapRolloff / (20 * log10(2));
			var dbapGains = ~numSpeakers.collect{|i|
				var distSq = normDist[i].squared;
				1.0 / ((distSq + dbapBlur.squared) ** (dbapA / 2.0));
			};

			var dbapSumSq = dbapGains.squared.sum;
			var dbapNormGains = dbapGains / sqrt(dbapSumSq);

			var vbapRawGains = Array.fill(~numSpeakers, 0);
			var vbapNormGains, vbapSumSq;
			var epsilon = 0.0001;

			var finalGains, surroundOut, lfeOut, finalHardwareOut;

			~pairs.do {|pair, i|
				var m11 = ~flatInvMatrices[(i*4)+0];
				var m12 = ~flatInvMatrices[(i*4)+1];
				var m21 = ~flatInvMatrices[(i*4)+2];
				var m22 = ~flatInvMatrices[(i*4)+3];

				var g1 = (biasedX * m11) + (biasedY * m12);
				var g2 = (biasedX * m21) + (biasedY * m22);

				var isValid = (g1 >= 0) * (g2 >= 0);

				vbapRawGains[pair[0]] = vbapRawGains[pair[0]] + (g1 * isValid);
				vbapRawGains[pair[1]] = vbapRawGains[pair[1]] + (g2 * isValid);
			};

			vbapSumSq = vbapRawGains.squared.sum;
			vbapNormGains = vbapRawGains / max(sqrt(vbapSumSq), epsilon);

			finalGains = (vbapNormGains * hybridWeight) + (dbapNormGains * (1.0 - hybridWeight));

			surroundOut = finalGains * sig;
			lfeOut = LPF.ar(sig, 120) * lfeLevel;

		finalHardwareOut = [
			surroundOut[0],
			surroundOut[1],
			surroundOut[2],
			lfeOut,
			surroundOut[3],
			surroundOut[4],
			surroundOut[5],
				surroundOut[6]
		];

		Out.ar(out, finalHardwareOut);
	}).add;

		~fl = 0; ~fr = 1; ~c = 2; ~lfe = 3;
		~sl = 4; ~sr = 5; ~rl = 6; ~rr = 7;

		SynthDef(\monitorHeadphones, {
			|inBus, out=0, amp=1|

			var input, left, right;
			var c,lfe,sl,sr,rl,rr;

			input = In.ar(inBus, 8);

			c = input[~c] * -3.dbamp;
			lfe = input[~lfe] * -10.dbamp;

			sl = input[~sl] * -6.dbamp;
			sr = input[~sr] * -6.dbamp;

			rl = LPF.ar(input[~rl], 5000) * -3.dbamp;
			rr = LPF.ar(input[~rr], 5000) * -3.dbamp;

			left = input[~fl] + c + lfe + sl + rl;
			right = input[~fr] + c + lfe + sr + rr;


			Out.ar(out, Limiter.ar([left,right]) * amp);
		}).add;


		s.sync;

		~network_address = NetAddr("127.0.0.1", 57120);
		~pos = "/source/position/";
		~control = "/source/control/";
		~cartesian = ~pos ++ "xyz";
		~spher = ~pos ++ "spherical";
		~vbapSpread = ~control ++ "vbapSpread";
		~dbapBlur = ~control ++ "dbapBlur";
		~hybridWeight = ~control ++ "hybridWeight";
		~masterGain = ~control ++ "gain";

		~soundEngine = Synth(\HybridPanner, [\out, 0, \bufnum, ~testTrack.bufnum, \roomRadiusMeters, ~roomRadiusMeters], target: s, addAction: \addToHead);

		OSCdef(\receiverXYZ, {|msg, time, addr, recvPort|
			var x,y,z;
			var path;
			path = msg[0]; x = msg[1]; y = msg[2]; z = msg[3];
		    ~soundEngine.set(\targetX, x, \targetY, y);
		}, ~cartesian);

		OSCdef(\receiverDBAP, {|msg, time, addr, recvPort|
			var dbapblur;
			var path;
			path = msg[0]; dbapblur = msg[1];
		    ~soundEngine.set(\dbapBlur, dbapblur);
		}, ~dbapBlur);

		OSCdef(\receiverVBAP, {|msg, time, addr, recvPort|
			var vbapspread;
			var path;
			path = msg[0]; vbapspread = msg[1];
		    ~soundEngine.set(\vbapSpread, vbapspread);
		}, ~vbapSpread);

		OSCdef(\receiverHybrid, {|msg, time, addr, recvPort|
			var weight;
			var path;
			path = msg[0]; weight = msg[1];
		    ~soundEngine.set(\hybridWeight, weight);
		}, ~hybridWeight);

		OSCdef(\receiverGain, {|msg, time, addr, recvPort|
			var gain;
			var path;
			path = msg[0]; gain = msg[1];
		    ~soundEngine.set(\masterGain, gain);
		}, ~masterGain);

		"System ready! OSC listeners active.".postln;
		}.fork;
	});
});
)
